CXX      = g++
CXXFLAGS = -std=c++17 -O2 -Wall -lpthread

server: main.cc
	mkdir -p logs
	$(CXX) -o $@ $^ $(CXXFLAGS)

.PHONY: clean run test

clean:
	rm -f server
	rm -f /tmp/faas_worker_*.sock
	rm -f logs/server.log logs/requests.log

run: server
	./server

test:
	python3 load_tester.py
