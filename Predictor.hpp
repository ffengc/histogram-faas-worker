/**
 * @file Predictor.hpp
 * @brief Predictive pre-warming engine.
 *        EWMA tracks the periodic traffic baseline; CUSUM detects sudden spikes;
 *        Little's Law (N = ceil(lambda * T) + margin) determines target worker count.
 *
 * CSCI 599: Network Systems for Cloud Computing
 * University of Southern California
 */

#ifndef __PREDICTOR_HPP__
#define __PREDICTOR_HPP__

#include <iostream>
#include <algorithm>
#include <cmath>
#include "log.hpp"

// Predictive pre-warming controller (V2.0 Plan).
//
// Algorithm:
//   1. EWMA  — smooths periodic baseline, filters white noise.
//   2. CUSUM — O(1) sudden-change detector; fires when traffic spikes above baseline.
//   3. Little's Law: N = ceil(lambda * T) + M_safety
//        lambda  = EWMA-predicted RPS (or current_rps*1.5 on CUSUM alarm)
//        T       = avg service time per request (dynamically updated via feedback)
//        M_safety = safety margin buffer
class Predictor {
private:
    double _alpha;            // EWMA smoothing factor (0.1–0.3)
    double _ewma;             // Current EWMA baseline

    double _cusum;            // CUSUM accumulator
    double _drift;            // Steady-state tolerance band (allowed deviation)
    double _threshold;        // CUSUM alarm threshold

    double _avg_service_time; // T: average service time per request (seconds)
    int    _safety_margin;    // M_safety: extra workers for prediction error buffer

public:
    Predictor(double alpha           = 0.2,
              double drift           = 5.0,
              double threshold       = 8.0,   // CUSUM alarm threshold (tuned for 2s window).
                                              // With true 20 RPS ramp and 2s windows:
                                              //   window1: CUSUM=8.6>8 → fires at ramp sec2,
                                              //   2s BEFORE spike peak, workers pre-warmed.
                                              // Safe at warmup: deviation=(2-2-5)<0 → CUSUM=0.
              double avg_service_time = 0.1,
              int    safety_margin   = 1)
        : _alpha(alpha), _ewma(0),
          _cusum(0), _drift(drift), _threshold(threshold),
          _avg_service_time(avg_service_time),
          _safety_margin(safety_margin) {}

    double GetAvgServiceTime() const { return _avg_service_time; }

    // Feedback from DispatchPool threads: feed observed end-to-end latency (seconds)
    // so T tracks real workload characteristics rather than a static guess.
    void UpdateServiceTime(double observed_seconds) {
        _avg_service_time = 0.1 * observed_seconds + 0.9 * _avg_service_time;
    }

    // Core function: called once per second with the observed RPS.
    // Returns the target total number of warm workers to maintain.
    int UpdateAndPredict(int current_rps) {
        // Step 1: EWMA — track periodic baseline
        if (_ewma == 0.0) {
            _ewma = current_rps;
        } else {
            _ewma = _alpha * current_rps + (1.0 - _alpha) * _ewma;
        }

        // Step 2: CUSUM — accumulate only when traffic is significantly above baseline
        _cusum = std::max(0.0, _cusum + current_rps - _ewma - _drift);

        double predicted_lambda = _ewma;

        if (_cusum > _threshold) {
            // Spike alarm: pre-warm aggressively for the anticipated peak
            logMessage(WARNING, "[Predictor] SPIKE DETECTED  CUSUM=%.2f  RPS=%d -> predicted_lambda=%.1f",
                       _cusum, current_rps, current_rps * 1.5);
            predicted_lambda = current_rps * 1.5;
            _cusum = 0; // reset after acting on the alarm
        }

        // Step 3: Little's Law  N = ceil(lambda * T) + M_safety
        int target = (int)std::ceil(predicted_lambda * _avg_service_time) + _safety_margin;

        logMessage(DEBUG, "[Predictor] RPS=%d  EWMA=%.2f  T=%.3fs  Target=%d",
                   current_rps, _ewma, _avg_service_time, target);

        return target;
    }

    // E2 — Reactive baseline:
    // No EWMA smoothing, no CUSUM spike detection.
    // Target is computed directly from the current observed RPS via Little's Law.
    // Responds only to what just happened — never pre-warms ahead of demand.
    int ReactivePredict(int current_rps) {
        int target = (int)std::ceil(current_rps * _avg_service_time) + _safety_margin;
        logMessage(DEBUG, "[Predictor/Reactive] RPS=%d  T=%.3fs  Target=%d",
                   current_rps, _avg_service_time, target);
        return target;
    }
};

#endif // __PREDICTOR_HPP__
