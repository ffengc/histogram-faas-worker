/**
 * @file main.cc
 * @brief Entry point. Ignores SIGPIPE and starts the web_server event loop on port 8080.
 *
 * CSCI 599: Network Systems for Cloud Computing
 * University of Southern California
 */

#include "web_server.hpp"
#include "log.hpp"
#include <memory>
#include <signal.h>
#include <sys/stat.h>

int main() {
    // Prevent crashes when writing to a disconnected client
    signal(SIGPIPE, SIG_IGN);

    // Ensure log directory exists before logMessage() tries to open files
    mkdir("logs", 0755);

    logMessage(NORMAL, "===== Edge FaaS Gateway starting (port 8080) =====");
    logMessage(NORMAL, "Logs -> logs/server.log");

    std::unique_ptr<fengcheng::web_server> svr(new fengcheng::web_server());
    svr->start();
    return 0;
}
