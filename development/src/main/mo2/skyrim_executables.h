#pragma once

namespace bridge::skyrim {
// Fixed by the manager adapter. A program title or HTTP field cannot
// register a different runtime image as the loader for these games.
struct Executables {
    const char* game;
    const char* loader;
};
inline constexpr Executables LE{"Skyrim.exe", "skse_loader.exe"};
inline constexpr Executables SE{"SkyrimSE.exe", "skse64_loader.exe"};
inline constexpr Executables VR{"SkyrimVR.exe", "sksevr_loader.exe"};
}
