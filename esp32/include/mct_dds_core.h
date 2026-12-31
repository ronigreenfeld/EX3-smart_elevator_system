#pragma once

// Pure C++17 Stateless MCT-DDS Allocation Core
// - Zero dynamic heap allocation (strictly static fixed-size arrays)
// - 64-bit IEEE-754 double precision for bit-exact parity with Python MCTDDSAllocator
// - Zero Arduino / Wi-Fi dependencies (compiles identically on ESP32-S3 and PC)

#include <algorithm>
#include <cmath>
#include <cstring>

namespace dds {

constexpr int MAX_ELEVATORS = 12;
constexpr int MAX_FLOORS = 64;
constexpr int MAX_QUEUE = 64;
constexpr int MAX_ID_LEN = 32;
constexpr double SCORE_EPS = 1e-9;

struct FloorSetFixed {
    bool is_range = true;
    int min_floor = 0;
    int max_floor = 0;
    int floors[MAX_FLOORS] = {0};
    int floor_count = 0;

    bool serves(int floor) const {
        if (is_range) {
            return floor >= min_floor && floor <= max_floor;
        }
        // Binary search on sorted floors array (supports negative & high-rise floors)
        int lo = 0;
        int hi = floor_count - 1;
        while (lo <= hi) {
            int mid = lo + (hi - lo) / 2;
            if (floors[mid] == floor) return true;
            if (floors[mid] < floor) lo = mid + 1;
            else hi = mid - 1;
        }
        return false;
    }
};

struct ElevatorSpecFixed {
    char id[MAX_ID_LEN] = {0};
    FloorSetFixed floors;
    int max_persons = 1;
    double max_weight_kg = 100.0;
    double door_open_s = 2.0;
    double door_close_s = 2.0;
    double max_speed_floors_per_s = 2.0;
    double acceleration_floors_per_s2 = 1.0;
    double boarding_mean_s = 1.0;

    bool serves(int src, int dst) const {
        return floors.serves(src) && floors.serves(dst);
    }
};

struct ElevatorStateFixed {
    char elevator_id[MAX_ID_LEN] = {0};
    double time_s = 0.0;
    int floor = 0;
    int queue[MAX_QUEUE] = {0};
    int queue_len = 0;
    int persons = 0;
    double load_kg = 0.0;
};

struct RequestFixed {
    char request_id[MAX_ID_LEN] = {0};
    double time_s = 0.0;
    int src = 0;
    int dst = 0;
};

struct ResponseFixed {
    char request_id[MAX_ID_LEN] = {0};
    char elevator_id[MAX_ID_LEN] = {0};
    bool ok = false;
};

class MCTDDSCore {
public:
    MCTDDSCore() = default;

    void init(
        const ElevatorSpecFixed* specs,
        int count,
        double nominal_weight_kg = 75.0,
        bool weight_by_persons = true
    ) {
        spec_count_ = (count > MAX_ELEVATORS) ? MAX_ELEVATORS : count;
        for (int i = 0; i < spec_count_; ++i) {
            specs_[i] = specs[i];
            if (!specs_[i].floors.is_range && specs_[i].floors.floor_count > 1) {
                std::sort(
                    specs_[i].floors.floors,
                    specs_[i].floors.floors + specs_[i].floors.floor_count
                );
            }
        }
        nominal_weight_kg_ = nominal_weight_kg;
        weight_by_persons_ = weight_by_persons;
    }

    static double travel_time(double delta_floors, double max_speed, double accel) {
        const double dist = std::fabs(delta_floors);
        if (dist <= 0.0) return 0.0;
        const double d_crit = (max_speed * max_speed) / accel;
        if (dist < d_crit) {
            return 2.0 * std::sqrt(dist / accel);
        }
        return (dist / max_speed) + (max_speed / accel);
    }

    static int dedupe_consecutive(int* arr, int len) {
        if (len <= 0) return 0;
        int out = 1;
        for (int i = 1; i < len; ++i) {
            if (arr[i] != arr[out - 1]) {
                arr[out++] = arr[i];
            }
        }
        return out;
    }

    static int sort_unique(int* arr, int len, bool descending) {
        if (len <= 0) return 0;
        if (descending) {
            std::sort(arr, arr + len, [](int a, int b) { return a > b; });
        } else {
            std::sort(arr, arr + len);
        }
        return dedupe_consecutive(arr, len);
    }

    static bool src_precedes_dst(const int* q, int len, int src, int dst) {
        int src_idx = -1;
        for (int i = 0; i < len; ++i) {
            if (q[i] == src) {
                src_idx = i;
                break;
            }
        }
        if (src_idx < 0) return false;
        for (int i = src_idx + 1; i < len; ++i) {
            if (q[i] == dst) return true;
        }
        return false;
    }

    static int insert_look(
        int start_floor,
        const int* queue,
        int queue_len,
        int src,
        int dst,
        bool force_after_first,
        int* out_q
    ) {
        if (force_after_first && queue_len > 0) {
            int head = queue[0];
            int tail_out[MAX_QUEUE];
            int tail_len = insert_look(
                head, queue + 1, queue_len - 1, src, dst, false, tail_out
            );
            int n = 0;
            out_q[n++] = head;
            for (int i = 0; i < tail_len && n < MAX_QUEUE; ++i) {
                out_q[n++] = tail_out[i];
            }
            return dedupe_consecutive(out_q, n);
        }

        if (queue_len == 0) {
            out_q[0] = src;
            out_q[1] = dst;
            return dedupe_consecutive(out_q, 2);
        }

        int direction = 0;
        for (int i = 0; i < queue_len; ++i) {
            if (queue[i] != start_floor) {
                direction = (queue[i] > start_floor) ? 1 : -1;
                break;
            }
        }
        if (direction == 0) {
            direction = (dst > src) ? 1 : -1;
        }

        int curr_sweep[MAX_QUEUE];
        int opp_sweep[MAX_QUEUE];
        int next_sweep[MAX_QUEUE];
        int curr_len = 0, opp_len = 0, next_len = 0;

        int phase = 0;
        int prev = start_floor;
        for (int i = 0; i < queue_len; ++i) {
            int stop = queue[i];
            if (phase == 0) {
                if ((direction == 1 && stop >= prev) || (direction == -1 && stop <= prev)) {
                    if (curr_len < MAX_QUEUE) curr_sweep[curr_len++] = stop;
                } else {
                    phase = 1;
                    if (opp_len < MAX_QUEUE) opp_sweep[opp_len++] = stop;
                }
            } else if (phase == 1) {
                if ((direction == 1 && stop <= prev) || (direction == -1 && stop >= prev)) {
                    if (opp_len < MAX_QUEUE) opp_sweep[opp_len++] = stop;
                } else {
                    phase = 2;
                    if (next_len < MAX_QUEUE) next_sweep[next_len++] = stop;
                }
            } else {
                if (next_len < MAX_QUEUE) next_sweep[next_len++] = stop;
            }
            prev = stop;
        }

        int call_dir = (dst > src) ? 1 : -1;
        bool ahead = (direction == 1) ? (src >= start_floor) : (src <= start_floor);

        if (call_dir == direction) {
            if (ahead) {
                if (curr_len < MAX_QUEUE) curr_sweep[curr_len++] = src;
                if (curr_len < MAX_QUEUE) curr_sweep[curr_len++] = dst;
            } else {
                if (next_len < MAX_QUEUE) next_sweep[next_len++] = src;
                if (next_len < MAX_QUEUE) next_sweep[next_len++] = dst;
            }
        } else {
            if (opp_len < MAX_QUEUE) opp_sweep[opp_len++] = src;
            if (opp_len < MAX_QUEUE) opp_sweep[opp_len++] = dst;
        }

        curr_len = sort_unique(curr_sweep, curr_len, direction == -1);
        opp_len = sort_unique(opp_sweep, opp_len, direction == 1);
        next_len = sort_unique(next_sweep, next_len, direction == -1);

        int n = 0;
        for (int i = 0; i < curr_len && n < MAX_QUEUE; ++i) out_q[n++] = curr_sweep[i];
        for (int i = 0; i < opp_len && n < MAX_QUEUE; ++i) out_q[n++] = opp_sweep[i];
        for (int i = 0; i < next_len && n < MAX_QUEUE; ++i) out_q[n++] = next_sweep[i];
        n = dedupe_consecutive(out_q, n);

        if (!src_precedes_dst(out_q, n, src, dst)) {
            if (n > 0 && out_q[n - 1] == src) {
                if (n < MAX_QUEUE) out_q[n++] = dst;
            } else {
                if (n < MAX_QUEUE) out_q[n++] = src;
                if (n < MAX_QUEUE) out_q[n++] = dst;
            }
            n = dedupe_consecutive(out_q, n);
        }
        return n;
    }

    static void find_src_dst_indices(
        const int* q, int len, int src, int dst, bool force_after_first,
        int& src_idx, int& dst_idx
    ) {
        if (force_after_first) {
            for (int i = 1; i < len; ++i) {
                if (q[i] == src) {
                    for (int j = i + 1; j < len; ++j) {
                        if (q[j] == dst) {
                            src_idx = i;
                            dst_idx = j;
                            return;
                        }
                    }
                }
            }
        }
        for (int i = 0; i < len; ++i) {
            if (q[i] == src) {
                for (int j = i + 1; j < len; ++j) {
                    if (q[j] == dst) {
                        src_idx = i;
                        dst_idx = j;
                        return;
                    }
                }
            }
        }
        src_idx = 0;
        dst_idx = (len > 1) ? 1 : 0;
    }

    static void estimate_etas(
        const ElevatorSpecFixed& spec,
        int start_floor,
        double start_time_s,
        const int* q,
        int q_len,
        const bool* merged_flags,
        double* out_etas
    ) {
        double t = start_time_s;
        int curr = start_floor;
        for (int i = 0; i < q_len; ++i) {
            int stop = q[i];
            if (stop != curr) {
                t += travel_time(
                    static_cast<double>(std::abs(stop - curr)),
                    spec.max_speed_floors_per_s,
                    spec.acceleration_floors_per_s2
                );
            }
            t += spec.door_open_s + spec.boarding_mean_s;
            if (merged_flags && merged_flags[i]) {
                t += spec.boarding_mean_s;
            }
            out_etas[i] = t;
            t += spec.door_close_s;
            curr = stop;
        }
    }

    double score_elevator(
        const ElevatorSpecFixed& spec,
        const ElevatorStateFixed& state,
        const RequestFixed& req,
        bool force_after_first
    ) const {
        int new_len = insert_look(
            state.floor, state.queue, state.queue_len, req.src, req.dst,
            force_after_first, scratch_new_q_
        );

        // O(S) two-pointer subsequence match BEFORE estimate_etas
        bool is_matched_new[MAX_QUEUE] = {false};
        int match_count = 0;
        int j = 0;
        for (int i = 0; i < state.queue_len; ++i) {
            int old_fl = state.queue[i];
            while (j < new_len && scratch_new_q_[j] != old_fl) {
                ++j;
            }
            if (j < new_len) {
                scratch_match_old_[match_count] = i;
                scratch_match_new_[match_count] = j;
                is_matched_new[j] = true;
                ++match_count;
                ++j;
            }
        }

        int src_idx = 0, dst_idx = 0;
        find_src_dst_indices(
            scratch_new_q_, new_len, req.src, req.dst, force_after_first, src_idx, dst_idx
        );

        bool merged_flags[MAX_QUEUE] = {false};
        if (src_idx >= 0 && src_idx < new_len && is_matched_new[src_idx]) {
            merged_flags[src_idx] = true;
        }
        if (dst_idx >= 0 && dst_idx < new_len && is_matched_new[dst_idx]) {
            merged_flags[dst_idx] = true;
        }

        estimate_etas(
            spec, state.floor, req.time_s, scratch_new_q_, new_len, merged_flags, scratch_etas_after_
        );
        const double t_new = scratch_etas_after_[dst_idx] - req.time_s;

        if (state.queue_len == 0) {
            return t_new;
        }

        estimate_etas(
            spec, state.floor, req.time_s, state.queue, state.queue_len, nullptr, scratch_etas_before_
        );

        double total_stop_delay = 0.0;
        for (int m = 0; m < match_count; ++m) {
            double delay =
                scratch_etas_after_[scratch_match_new_[m]] - scratch_etas_before_[scratch_match_old_[m]];
            if (delay > 0.0) {
                total_stop_delay += delay;
            }
        }

        double w_stop = 1.0;
        if (weight_by_persons_) {
            double ratio = static_cast<double>(state.persons) / static_cast<double>(state.queue_len);
            if (ratio > 1.0) w_stop = ratio;
        }
        return t_new + w_stop * total_stop_delay;
    }

    ResponseFixed allocate(
        const RequestFixed& req,
        const ElevatorStateFixed* states,
        int state_count
    ) const {
        ResponseFixed resp;
        std::strncpy(resp.request_id, req.request_id, MAX_ID_LEN - 1);
        resp.ok = false;

        int elig_spec_idx[MAX_ELEVATORS];
        int elig_state_idx[MAX_ELEVATORS];
        int elig_count = 0;

        int avail_spec_idx[MAX_ELEVATORS];
        int avail_state_idx[MAX_ELEVATORS];
        int avail_count = 0;

        for (int s = 0; s < state_count; ++s) {
            int sp_idx = find_spec_index(states[s].elevator_id);
            if (sp_idx < 0) continue;
            const auto& sp = specs_[sp_idx];
            if (!sp.serves(req.src, req.dst)) continue;

            if (elig_count < MAX_ELEVATORS) {
                elig_spec_idx[elig_count] = sp_idx;
                elig_state_idx[elig_count] = s;
                ++elig_count;
            }
            if (has_capacity(sp, states[s])) {
                if (avail_count < MAX_ELEVATORS) {
                    avail_spec_idx[avail_count] = sp_idx;
                    avail_state_idx[avail_count] = s;
                    ++avail_count;
                }
            }
        }

        if (elig_count == 0) {
            return resp;
        }

        const bool all_full = (avail_count == 0);
        const int* cand_specs = all_full ? elig_spec_idx : avail_spec_idx;
        const int* cand_states = all_full ? elig_state_idx : avail_state_idx;
        const int cand_count = all_full ? elig_count : avail_count;

        int best_spec_idx = -1;
        double best_score = 0.0;
        int best_q_len = 0;
        int best_dist = 0;

        for (int c = 0; c < cand_count; ++c) {
            const auto& sp = specs_[cand_specs[c]];
            const auto& st = states[cand_states[c]];
            const bool force_after = all_full && (st.queue_len > 0);
            const double score = score_elevator(sp, st, req, force_after);
            const int q_len = st.queue_len;
            const int dist = std::abs(st.floor - req.src);

            bool better = false;
            if (best_spec_idx < 0) {
                better = true;
            } else if (score < best_score - SCORE_EPS) {
                better = true;
            } else if (std::fabs(score - best_score) <= SCORE_EPS) {
                if (q_len < best_q_len) {
                    better = true;
                } else if (q_len == best_q_len) {
                    if (dist < best_dist) {
                        better = true;
                    } else if (dist == best_dist) {
                        if (std::strcmp(sp.id, specs_[best_spec_idx].id) < 0) {
                            better = true;
                        }
                    }
                }
            }

            if (better) {
                best_spec_idx = cand_specs[c];
                best_score = score;
                best_q_len = q_len;
                best_dist = dist;
            }
        }

        if (best_spec_idx >= 0) {
            std::strncpy(resp.elevator_id, specs_[best_spec_idx].id, MAX_ID_LEN - 1);
            resp.ok = true;
        }
        return resp;
    }

private:
    ElevatorSpecFixed specs_[MAX_ELEVATORS];
    int spec_count_ = 0;
    double nominal_weight_kg_ = 75.0;
    bool weight_by_persons_ = true;

    // Static scratch buffers (stored in BSS/member memory, not on loopTask stack)
    mutable int scratch_new_q_[MAX_QUEUE] = {0};
    mutable int scratch_match_old_[MAX_QUEUE] = {0};
    mutable int scratch_match_new_[MAX_QUEUE] = {0};
    mutable double scratch_etas_after_[MAX_QUEUE] = {0.0};
    mutable double scratch_etas_before_[MAX_QUEUE] = {0.0};

    int find_spec_index(const char* eid) const {
        for (int i = 0; i < spec_count_; ++i) {
            if (std::strcmp(specs_[i].id, eid) == 0) return i;
        }
        return -1;
    }

    bool has_capacity(const ElevatorSpecFixed& sp, const ElevatorStateFixed& st) const {
        return (st.persons + 1 <= sp.max_persons) &&
               (st.load_kg + nominal_weight_kg_ <= sp.max_weight_kg + 1e-9);
    }
};

}  // namespace dds
