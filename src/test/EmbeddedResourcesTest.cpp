#ifndef __APPLE__

#include <catch2/catch_test_macros.hpp>

#include "VmpcJuceResourceUtil.hpp"

TEST_CASE("VMPC resources retain their paths and binary data", "[resources]")
{
    using vmpc_juce::VmpcJuceResourceUtil;

    CHECK(VmpcJuceResourceUtil::resourceExists("fonts/FiraCode-SemiBold.ttf"));
    const auto font = VmpcJuceResourceUtil::getResourceData(
        "fonts/FiraCode-SemiBold.ttf");
    REQUIRE(font.size() >= 4);
    CHECK(static_cast<unsigned char>(font[0]) == 0);
    CHECK(static_cast<unsigned char>(font[1]) == 1);
    CHECK(static_cast<unsigned char>(font[2]) == 0);
    CHECK(static_cast<unsigned char>(font[3]) == 0);

    CHECK_FALSE(VmpcJuceResourceUtil::resourceExists("missing-resource"));
    CHECK(VmpcJuceResourceUtil::getResourceData("missing-resource").empty());
}

#endif
