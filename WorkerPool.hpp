/**
 * @file WorkerPool.hpp
 * @brief Process pool. Forks Python worker subprocesses and recycles them via
 *        a Unix Domain Socket. Includes a scavenger thread for scale-down:
 *        workers idle longer than idle_timeout_s are killed with SIGKILL.
 *
 * CSCI 599: Network Systems for Cloud Computing
 * University of Southern California
 */

#ifndef __WORKER_POOL_HPP__
#define __WORKER_POOL_HPP__

#include <iostream>
#include <string>
#include <queue>
#include <unordered_map>
#include <vector>
#include <unistd.h>
#include <sys/wait.h>
#include <thread>
#include <mutex>
#include <atomic>
#include <chrono>
#include "log.hpp"

namespace fengcheng {

class WorkerPool {
    using Clock     = std::chrono::steady_clock;
    using TimePoint = Clock::time_point;

    struct IdleEntry {
        int       id;
        TimePoint became_idle_at;
    };

private:
    std::string                       _sock_path_prefix;
    std::unordered_map<int, pid_t>    _workers;       // id -> pid (alive: warm + busy)
    std::queue<IdleEntry>             _idle_queue;     // FIFO with timestamps
    std::mutex                        _mtx;

    int                               _next_id;        // monotonic, never reused
    int                               _alive_count;    // alive workers (warm + busy)
    int                               _idle_timeout_s; // 0 = never kill

    std::thread                       _scavenger;
    std::atomic<bool>                 _stop_scavenger;

public:
    WorkerPool(const std::string& prefix = "/tmp/faas_worker_",
               int idle_timeout_s = 0)
        : _sock_path_prefix(prefix),
          _next_id(0), _alive_count(0),
          _idle_timeout_s(idle_timeout_s),
          _stop_scavenger(false) {
        if (_idle_timeout_s > 0) {
            _scavenger = std::thread(&WorkerPool::_scavenge, this);
            logMessage(NORMAL, "[WorkerPool] Scale-down enabled: idle_timeout=%ds", _idle_timeout_s);
        }
    }

    ~WorkerPool() {
        _stop_scavenger.store(true);
        if (_scavenger.joinable()) _scavenger.join();

        std::lock_guard<std::mutex> lock(_mtx);
        for (auto& [id, pid] : _workers) {
            kill(pid, SIGKILL);
            waitpid(pid, nullptr, 0);
            unlink(GetSockPath(id).c_str());
        }
    }

    // Two-phase fork: collect IDs under lock, fork outside lock.
    // ScaleTo compares against _alive_count (not _total_workers),
    // so killing workers allows the pool to fork fresh ones later.
    void ScaleTo(int target) {
        std::vector<std::pair<int, std::string>> to_fork;
        {
            std::lock_guard<std::mutex> lock(_mtx);
            if (target > _alive_count) {
                int need = target - _alive_count;
                logMessage(NORMAL, "[WorkerPool] Scale up: +%d workers (alive %d -> %d)",
                           need, _alive_count, target);
                for (int i = 0; i < need; ++i) {
                    ++_next_id;
                    ++_alive_count;
                    to_fork.push_back({ _next_id, GetSockPath(_next_id) });
                }
            }
        }

        for (auto& [id, sock_path] : to_fork) {
            pid_t pid = fork();
            if (pid == 0) {
                for (int fd = 3; fd < 1024; fd++) close(fd);
                execlp("python3", "python3", "worker.py", sock_path.c_str(), nullptr);
                exit(1);
            }
            {
                std::lock_guard<std::mutex> lock(_mtx);
                _workers[id] = pid;
            }

            // Worker cold-starts for ~900ms; timer thread promotes it to idle once ready.
            std::thread([this, id]() {
                usleep(900000);
                std::lock_guard<std::mutex> lock(_mtx);
                // Guard: scavenger can't kill warming workers (they're not in idle_queue yet),
                // but double-check the worker is still tracked as alive.
                if (_workers.count(id)) {
                    _idle_queue.push({ id, Clock::now() });
                    logMessage(NORMAL, "[WorkerPool] Worker %d ready. Idle=%zu Alive=%d",
                               id, _idle_queue.size(), _alive_count);
                }
            }).detach();
        }
    }

    // Returns a warm worker id (removes from idle queue), or -1 if empty.
    // Caller MUST call ReturnWorkerId() when done, or the slot leaks.
    int GetIdleWorkerId() {
        std::lock_guard<std::mutex> lock(_mtx);
        if (_idle_queue.empty()) return -1;
        int id = _idle_queue.front().id;
        _idle_queue.pop();
        return id;
    }

    // Return a worker to the idle pool after finishing a request.
    // Resets its idle timestamp so the scavenger gives it a fresh lease.
    void ReturnWorkerId(int id) {
        std::lock_guard<std::mutex> lock(_mtx);
        // Only return if still alive (scavenger might have killed it while it was "busy",
        // which can't actually happen, but defensive check costs nothing)
        if (_workers.count(id)) {
            _idle_queue.push({ id, Clock::now() });
        }
    }

    std::string GetSockPath(int id) const {
        return _sock_path_prefix + std::to_string(id) + ".sock";
    }

    int IdleCount() {
        std::lock_guard<std::mutex> lock(_mtx);
        return (int)_idle_queue.size();
    }

    int AliveCount() {
        std::lock_guard<std::mutex> lock(_mtx);
        return _alive_count;
    }

private:
    // Background scavenger: every second, kill workers idle longer than _idle_timeout_s.
    // Safety: only kills workers in _idle_queue. A "busy" worker is not in the queue
    // (it was popped by GetIdleWorkerId), so it is never touched here.
    void _scavenge() {
        while (!_stop_scavenger.load()) {
            std::this_thread::sleep_for(std::chrono::seconds(1));

            auto now = Clock::now();
            std::lock_guard<std::mutex> lock(_mtx);

            // The queue is FIFO: front() is the worker that became idle earliest.
            // Stop as soon as the front is within the timeout (all newer entries are too).
            while (!_idle_queue.empty()) {
                auto& front = _idle_queue.front();
                double idle_s = std::chrono::duration<double>(now - front.became_idle_at).count();
                if (idle_s < _idle_timeout_s) break;

                int id = front.id;
                _idle_queue.pop();

                auto it = _workers.find(id);
                if (it != _workers.end()) {
                    kill(it->second, SIGKILL);
                    waitpid(it->second, nullptr, WNOHANG); // non-blocking reap
                    _workers.erase(it);
                }
                unlink(GetSockPath(id).c_str());
                --_alive_count;

                logMessage(NORMAL,
                    "[WorkerPool] Worker %d expired (idle %.1fs > %ds), killed. Alive=%d",
                    id, idle_s, _idle_timeout_s, _alive_count);
            }
        }
    }
};

} // namespace fengcheng

#endif // __WORKER_POOL_HPP__
