/**
 * @file web_server.hpp
 * @brief Business logic layer. Owns WorkerPool, Predictor, and DispatchPool.
 *        Counts RPS per second and drives predictive pre-warming via ScaleTo().
 *
 * CSCI 599: Network Systems for Cloud Computing
 * University of Southern California
 */

#ifndef __WEB_SERVER_HPP__
#define __WEB_SERVER_HPP__

#include "tcp_server.hpp"
#include "util.hpp"
#include "WorkerPool.hpp"
#include "Predictor.hpp"
#include "DispatchPool.hpp"
#include <iostream>
#include <memory>
#include <chrono>
#include <sys/socket.h>
#include <sys/un.h>
#include <string.h>
#include <unistd.h>

#define PORT 8080

// Cold-start fallback response (sent when no warm worker is available).
// Includes the simulated 800ms cold-start delay to make the penalty visible.
static const char* COLD_START_FALLBACK =
    "HTTP/1.1 200 OK\r\n"
    "Content-Length: 21\r\n"
    "Connection: close\r\n\r\n"
    "[Cold Start Fallback]";

namespace fengcheng {

class web_server {
private:
    std::unique_ptr<fengcheng::tcp_server> __reactor;
    fengcheng::WorkerPool                  __worker_pool;
    Predictor                         __predictor;
    DispatchPool                      __dispatch_pool;

    int    __current_second_req_count;
    time_t __last_time;

public:
    web_server(int port = PORT)
        : __worker_pool("/tmp/faas_worker_", 6),  // idle_timeout=6s: kills workers after 6s idle (enables scale-down)
          __dispatch_pool(64),           // 64 threads: handles 30 RPS × 0.8s cold = 24 simultaneous
          __current_second_req_count(0) {
        __reactor = std::unique_ptr<fengcheng::tcp_server>(new fengcheng::tcp_server(port));
        __last_time = time(nullptr);
    }

    ~web_server() = default;

    void start() {
        __reactor->dispather(
            std::bind(&web_server::respones, this,
                      std::placeholders::_1, std::placeholders::_2));
    }

    // Called on the Reactor thread for every complete HTTP request.
    // MUST return quickly — no blocking I/O here.
    // All UDS connect/send/recv work is pushed to DispatchPool threads.
    void respones(fengcheng::connection* conn, std::string& request) {
        // Parse HTTP: find the body after the blank line
        auto pos = request.find("\r\n\r\n");
        if (pos == std::string::npos) return; // incomplete request — wait for more data
        std::string body = request.substr(pos + 4); // copy before clearing buffer
        conn->__in_buffer.clear();

        // --- Control plane: update predictor once per second ---
        __current_second_req_count++;
        time_t now = time(nullptr);
        if (now - __last_time >= 1) {
            int rps = __current_second_req_count;
            __last_time = now;
            __current_second_req_count = 0;

            int target = __predictor.UpdateAndPredict(rps);
            logMessage(NORMAL, "[WebServer] RPS=%d  IdleWorkers=%d  Target=%d",
                       rps, __worker_pool.IdleCount(), target);
            __worker_pool.ScaleTo(target); // non-blocking since we fixed the mutex
        }

        // Save everything we need BEFORE detaching the connection object
        int                client_fd  = conn->__sock;
        fengcheng::tcp_server*  tsvr       = conn->__tsvr;
        fengcheng::WorkerPool*  pool_ptr   = &__worker_pool;
        Predictor*         pred_ptr   = &__predictor;

        int worker_id = __worker_pool.GetIdleWorkerId();

        // Detach the client fd from the Reactor: removes from epoll + connection_map,
        // deletes the connection object, but does NOT close the fd.
        // Ownership transfers to the DispatchPool task — it must close(client_fd).
        tsvr->detach_connection(client_fd);
        // conn is now a dangling pointer — never touch it again after this line.

        if (worker_id == -1) {
            // No warm workers available: send cold-start fallback in a dispatch thread.
            // The 800ms sleep simulates the cold-start penalty for measurement purposes.
            __dispatch_pool.push([client_fd]() {
                usleep(800000);
                send(client_fd, COLD_START_FALLBACK, strlen(COLD_START_FALLBACK), MSG_NOSIGNAL);
                close(client_fd);
            });
            logMessage(WARNING, "[WebServer] No idle worker — queued cold-start fallback (fd=%d)", client_fd);
            return;
        }

        std::string sock_path = __worker_pool.GetSockPath(worker_id);

        // Dispatch the full UDS pipeline to a worker thread.
        // The Reactor returns immediately and continues processing other events.
        __dispatch_pool.push([client_fd, body, worker_id, sock_path, pool_ptr, pred_ptr]() {
            auto t_start = std::chrono::steady_clock::now();

            // --- Connect to the pre-warmed Python worker via Unix Domain Socket ---
            int worker_fd = socket(AF_UNIX, SOCK_STREAM, 0);
            if (worker_fd < 0) {
                pool_ptr->ReturnWorkerId(worker_id);
                close(client_fd);
                return;
            }

            struct sockaddr_un addr;
            addr.sun_family = AF_UNIX;
            strncpy(addr.sun_path, sock_path.c_str(), sizeof(addr.sun_path) - 1);

            if (connect(worker_fd, (struct sockaddr*)&addr, sizeof(addr)) < 0) {
                logMessage(ERROR, "[Dispatch] connect to worker %d failed: %s",
                           worker_id, strerror(errno));
                close(worker_fd);
                pool_ptr->ReturnWorkerId(worker_id);
                const char* err = "HTTP/1.1 500 Internal Server Error\r\n"
                                  "Content-Length: 0\r\nConnection: close\r\n\r\n";
                send(client_fd, err, strlen(err), MSG_NOSIGNAL);
                close(client_fd);
                return;
            }

            // --- Forward request body to Python worker ---
            if (send(worker_fd, body.c_str(), body.size(), MSG_NOSIGNAL) < 0) {
                logMessage(ERROR, "[Dispatch] send to worker %d failed: %s",
                           worker_id, strerror(errno));
                close(worker_fd);
                pool_ptr->ReturnWorkerId(worker_id);
                close(client_fd);
                return;
            }
            // Signal EOF to the worker so it knows the full request arrived
            shutdown(worker_fd, SHUT_WR);

            // --- Receive complete response from Python worker (blocking until EOF) ---
            std::string result;
            char buf[4096];
            while (true) {
                ssize_t n = recv(worker_fd, buf, sizeof(buf) - 1, 0);
                if (n > 0) {
                    result.append(buf, n);
                } else if (n == 0) {
                    break; // EOF: worker closed the connection after sending response
                } else {
                    if (errno == EINTR) continue;
                    logMessage(ERROR, "[Dispatch] recv from worker %d failed: %s",
                               worker_id, strerror(errno));
                    break;
                }
            }
            close(worker_fd);

            // Worker is free for the next request
            pool_ptr->ReturnWorkerId(worker_id);

            // Feed measured service time back to the predictor (Little's Law T)
            auto t_end = std::chrono::steady_clock::now();
            double elapsed = std::chrono::duration<double>(t_end - t_start).count();
            pred_ptr->UpdateServiceTime(elapsed);

            // --- Send result back to the original HTTP client ---
            if (!result.empty()) {
                send(client_fd, result.c_str(), result.size(), MSG_NOSIGNAL);
            }
            close(client_fd); // we own this fd — close it when done
        });
    }
};

} // namespace fengcheng

#endif
