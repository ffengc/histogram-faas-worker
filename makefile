CXX      = g++
CXXFLAGS = -std=c++17 -O2 -Wall -lpthread

HEADERS  = DispatchPool.hpp log.hpp poll.hpp Predictor.hpp sock.hpp \
           tcp_server.hpp util.hpp web_server.hpp WorkerPool.hpp

server: main.cc $(HEADERS)
	mkdir -p logs
	$(CXX) -o $@ main.cc $(CXXFLAGS)

.PHONY: clean run test

clean:
	rm -f server
	rm -f /tmp/faas_worker_*.sock
	rm -f logs/server.log logs/requests.log

run: server
	./server

test:
	python3 load_tester.py
