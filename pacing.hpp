#pragma once
#include <algorithm>
#include <cstdint>
#include <optional>
#include <stdexcept>

namespace fg320 {
using ns = std::int64_t;
struct Frame { std::uint64_t id; ns capture; }; // monotonically increasing source sequence + QPC-derived ns
struct Flow { std::uint64_t previous, current; }; // only publish after completion
struct Decision {
    enum Kind { Real, Predicted, NoOutput } kind = NoOutput;
    std::uint64_t frame = 0;
    double alpha = 0.;
};
// Single-owner scheduling state. GPU resource lifetimes and producer fences are external.
class Pacer {
    static constexpr ns second = 1'000'000'000;
    int hz_;
    ns epoch_;
    std::uint64_t slot_ = 0;
    std::optional<Frame> prev_, latest_;
    std::optional<Flow> flow_;
    std::uint64_t last_real_ = 0;
    bool shown_ = false;
public:
    explicit Pacer(ns epoch, int hz = 320) : hz_(hz), epoch_(epoch) {
        if (hz < 1 || hz > 1000) throw std::invalid_argument("invalid target Hz");
    }
    ns deadline() const {
        return epoch_ + static_cast<ns>(slot_ / hz_) * second +
            static_cast<ns>(slot_ % hz_) * second / hz_;
    }
    // Skip expired slots; never submit a burst to catch up.
    void skip_expired(ns now) {
        if (now <= deadline() || now < epoch_) return;
        const auto elapsed = static_cast<std::uint64_t>(now - epoch_);
        const auto due = (elapsed / second) * hz_ + ((elapsed % second) * hz_) / second;
        slot_ = std::max(slot_, due);
    }
    void advance() { ++slot_; }
    bool accept(Frame f) {
        if (latest_ && (f.id <= latest_->id || f.capture <= latest_->capture)) return false;
        prev_ = latest_; latest_ = f; flow_.reset(); return true;
    }
    bool publish(Flow f) {
        if (!prev_ || !latest_ || f.previous != prev_->id || f.current != latest_->id) return false;
        flow_ = f; return true;
    }
    // scanoutEstimate is the predicted display time, not submission time.
    // Prediction bound is explicit; no repeated frame is counted as a generated frame.
    Decision choose(ns scanoutEstimate, double maxAlpha = 1.0) const {
        if (!latest_ || scanoutEstimate < latest_->capture) return {};
        if (!shown_ || latest_->id != last_real_) return {Decision::Real, latest_->id, 0.};
        if (!prev_ || !flow_ || !(maxAlpha > 0.)) return {};
        const double alpha = double(scanoutEstimate - latest_->capture) / double(latest_->capture - prev_->capture);
        if (!(alpha > 0. && alpha <= maxAlpha)) return {};
        return {Decision::Predicted, latest_->id, alpha};
    }
    // Only mark real frames when accepted for submission; actual display is tracked separately.
    void submitted(Decision d) {
        if (d.kind == Decision::Real) { last_real_ = d.frame; shown_ = true; }
    }
};
} // namespace fg320
