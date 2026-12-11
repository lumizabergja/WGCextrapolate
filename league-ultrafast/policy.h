#pragma once
#include <algorithm>
#include <cmath>
inline float prediction_factor(double age, double frameInterval, bool valid, bool enabled) {
 if (!valid || !enabled || !std::isfinite(age) || !std::isfinite(frameInterval) || frameInterval < .001 || frameInterval > .1 || age < 0 || age > .100) return 0.f;
 double fade=std::clamp((.100-age)/.040,0.,1.);
 return float(std::clamp(age/frameInterval,0.,1.)*fade);
}