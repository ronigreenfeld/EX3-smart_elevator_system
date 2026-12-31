// Standalone PC C++17 unit/parity self-test for dds::MCTDDSCore (zero Arduino/Wi-Fi deps).
// Compile on any machine with g++ / clang++:
//   g++ -std=c++17 -O2 -Iesp32/include esp32/test_pc_parity/parity_runner.cpp -o parity_runner
//   ./parity_runner

#include <cassert>
#include <cmath>
#include <cstdio>
#include <cstring>

#include "mct_dds_core.h"

static dds::ElevatorSpecFixed make_office_car(const char* id) {
    dds::ElevatorSpecFixed sp;
    std::strncpy(sp.id, id, dds::MAX_ID_LEN - 1);
    sp.floors.is_range = true;
    sp.floors.min_floor = 0;
    sp.floors.max_floor = 20;
    sp.max_persons = 10;
    sp.max_weight_kg = 800.0;
    sp.door_open_s = 2.0;
    sp.door_close_s = 2.0;
    sp.max_speed_floors_per_s = 2.0;
    sp.acceleration_floors_per_s2 = 1.0;
    sp.boarding_mean_s = 1.2;
    return sp;
}

int main() {
    dds::ElevatorSpecFixed specs[2] = {make_office_car("E1"), make_office_car("E2")};
    dds::MCTDDSCore core;
    core.init(specs, 2, 75.0, true);

    // 1. Empty queue zero-division guard + nearest car
    {
        dds::ElevatorStateFixed st[2];
        std::strcpy(st[0].elevator_id, "E1");
        st[0].floor = 0; st[0].queue_len = 0; st[0].persons = 0; st[0].load_kg = 0.0;
        std::strcpy(st[1].elevator_id, "E2");
        st[1].floor = 10; st[1].queue_len = 0; st[1].persons = 0; st[1].load_kg = 0.0;

        dds::RequestFixed req;
        std::strcpy(req.request_id, "R0001");
        req.time_s = 0.0; req.src = 0; req.dst = 12;

        auto resp = core.allocate(req, st, 2);
        assert(resp.ok && std::strcmp(resp.elevator_id, "E1") == 0);
    }

    // 2. Shared destination clustering (E1 already stops at [0, 12], E2 at [0, 15])
    {
        dds::ElevatorStateFixed st[2];
        std::strcpy(st[0].elevator_id, "E1");
        st[0].floor = 0; st[0].queue[0] = 0; st[0].queue[1] = 12; st[0].queue_len = 2;
        st[0].persons = 2; st[0].load_kg = 150.0;

        std::strcpy(st[1].elevator_id, "E2");
        st[1].floor = 0; st[1].queue[0] = 0; st[1].queue[1] = 15; st[1].queue_len = 2;
        st[1].persons = 2; st[1].load_kg = 150.0;

        dds::RequestFixed req;
        std::strcpy(req.request_id, "R0002");
        req.time_s = 0.0; req.src = 0; req.dst = 12;

        auto resp = core.allocate(req, st, 2);
        assert(resp.ok && std::strcmp(resp.elevator_id, "E1") == 0);
    }

    // 3. Persons weighting penalizes crowded car (E1 has 8 pax vs E2 has 1 pax)
    {
        dds::ElevatorStateFixed st[2];
        std::strcpy(st[0].elevator_id, "E1");
        st[0].floor = 0; st[0].queue[0] = 0; st[0].queue[1] = 15; st[0].queue_len = 2;
        st[0].persons = 8; st[0].load_kg = 600.0;

        std::strcpy(st[1].elevator_id, "E2");
        st[1].floor = 0; st[1].queue[0] = 0; st[1].queue[1] = 15; st[1].queue_len = 2;
        st[1].persons = 1; st[1].load_kg = 75.0;

        dds::RequestFixed req;
        std::strcpy(req.request_id, "R0003");
        req.time_s = 0.0; req.src = 0; req.dst = 7;

        auto resp = core.allocate(req, st, 2);
        assert(resp.ok && std::strcmp(resp.elevator_id, "E2") == 0);
    }

    // 4. Non-contiguous & negative floors (basement -2, skipped floor 3)
    {
        dds::ElevatorSpecFixed bspec = make_office_car("R1");
        bspec.floors.is_range = false;
        int fls[] = {-2, -1, 0, 1, 2, 4, 5};
        bspec.floors.floor_count = 7;
        for (int i = 0; i < 7; ++i) bspec.floors.floors[i] = fls[i];
        assert(bspec.floors.serves(-2));
        assert(!bspec.floors.serves(3));
        assert(bspec.floors.serves(5));
    }

    std::printf("ALL C++ MCTDDSCore parity self-tests PASSED!\n");
    return 0;
}
