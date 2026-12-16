// ds-os quick overlay: the "Switch system" entry. STUB (tests first): nothing is offered yet.
#pragma once
#include <string>
#include <vector>
#include "core/eternalos/overlay_model.h"

namespace EternalOS {

struct Home {
    std::string id, label;
    bool enabled = true;
};
enum class SwitchRule { Hidden, AtMenu, SaveFirst };

inline std::vector<Home> ParseHomes(const std::string&) { return {}; }
inline std::string ParseCurrentMode(const std::string&) { return {}; }
inline SwitchRule RuleFor(const std::string&, bool) { return SwitchRule::Hidden; }
inline void ApplySwitchRow(RowSet&, const std::string&, bool, const std::vector<Home>&) {}

} // namespace EternalOS
