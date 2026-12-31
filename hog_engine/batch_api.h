namespace {
struct Batch {
    vector<unique_ptr<Match>> games;
    array<float,96> tiles;
    int threads;
    void read(int i, Frame* output) {
        auto& m = *games[i];
        m.read(output[2*i],m.seat,tiles.data());
        m.read(output[2*i+1],1-m.seat,tiles.data());
    }
};
}

API int frame_bytes() { return sizeof(Frame); }
API int task_fields() { return Match::FIELDS; }

API Batch* create_batch(int n, int threads, const uint32_t* tasks, const double* weights,
                        const float* tiles, Frame* output) {
    try {
        auto b = make_unique<Batch>();
        b->threads = threads;
        copy_n(tiles,b->tiles.size(),b->tiles.begin());
        for (int i=0; i<n; ++i, tasks+=Match::FIELDS) {
            b->games.push_back(make_unique<Match>(tasks,weights));
            b->read(i,output);
        }
        return b.release();
    } catch (...) { return nullptr; }
}

API void destroy_batch(Batch* b) { delete b; }

API int step_batch(Batch* b, const int32_t* actions, Frame* output) {
    int n = int(b->games.size()), errors = 0;
    #ifdef _OPENMP
    #pragma omp parallel for schedule(static) num_threads(b->threads) reduction(+:errors)
    #endif
    for (int i=0; i<n; ++i) {
        try {
            auto& m = *b->games[i];
            if (m.done()) continue;
            m.step(actions+2*i);
            b->read(i,output);
        } catch (...) { ++errors; }
    }
    return errors;
}
