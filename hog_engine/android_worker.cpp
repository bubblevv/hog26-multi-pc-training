// One offline classic simulator per ADB exec stream. No Android app or listener.
#include "batch.cpp"

namespace {
// Host and Android ABIs are little endian. The handshake checks the layout.
bool receive(void* data, size_t bytes) {
    return bool(cin.read(static_cast<char*>(data), bytes));
}

void sendFrames(const vector<Frame>& frames) {
    cout.write(reinterpret_cast<const char*>(frames.data()), frames.size()*sizeof(Frame));
    cout.flush();
}

int serve() {
    const uint32_t hello[] = {1, sizeof(Frame), Match::FIELDS, MOVES};
    cout.write("HOGB", 4);
    cout.write(reinterpret_cast<const char*>(hello), sizeof(hello)).flush();
    unique_ptr<Batch> batch;
    vector<Frame> frames;
    vector<int32_t> actions;
    for (char op; cin.get(op);) {
        if (op == 'Q') return 0;
        if (op == 'S') {
            if (!batch || !receive(actions.data(), actions.size()*sizeof(int32_t))) return 1;
            for (size_t i=0; i<actions.size(); ++i) {
                int a = actions[i];
                if (a < -1 || a >= MOVES ||
                    (!frames[i].done && a >= 0 && !frames[i].mask[a])) return 1;
            }
            if (step_batch(batch.get(), actions.data(), frames.data())) return 1;
            sendFrames(frames);
            continue;
        }
        if (op != 'R' && op != 'C') return 1;
        uint32_t head[2];
        if (!receive(head, sizeof(head))) return 1;
        const auto n = head[0], threads = head[1];
        if (!n || n > 512 || !threads || threads > 64) return 1;
        vector<uint32_t> tasks(n*Match::FIELDS);
        if (!receive(tasks.data(), tasks.size()*sizeof(uint32_t))) return 1;
        for (size_t i=0; i<tasks.size(); i+=Match::FIELDS) {
            if (tasks[i+1]>1 || tasks[i+2]>=decks.size() || tasks[i+3]>1 ||
                (tasks[i+2] && tasks[i+3])) return 1;
        }
        if (op == 'C') {
            // Compare to the original single-game entry on the same libc++.
            // std::shuffle is implementation-defined across desktop and Android.
            for (size_t i=0; i<tasks.size(); i+=Match::FIELDS)
                battle(tasks[i], tasks[i+1], tasks[i+2], Policy{}, Policy{}, false);
            cout.flush();
            continue;
        }
        Policy weights;
        array<float,96> tiles;
        if (!receive(weights.data(), sizeof(weights)) || !receive(tiles.data(), sizeof(tiles))) return 1;
        batch.reset();
        frames.resize(2*n);
        actions.resize(2*n);
        batch.reset(create_batch(n, threads, tasks.data(), weights.data(), tiles.data(), frames.data()));
        if (!batch) return 1;
        sendFrames(frames);
    }
    return 0;
}
}

int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);
    try { return serve(); } catch (...) { return 1; }
}
