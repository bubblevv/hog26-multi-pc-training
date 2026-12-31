// Batched access to the existing scenario. Keep hog_cpu.cpp byte-identical
// because old evolutionary checkpoints authenticate it.
#ifdef _MSC_VER
#pragma warning(push)
#pragma warning(disable:4715)
#endif
#define main classic_runner_main
#include "../hog_cpu.cpp"
#undef main
#ifdef _MSC_VER
#pragma warning(pop)
#endif

namespace { int baseCard(int id) { return id; } }
#include "observation.h"

namespace {
struct Match : Battle {
    static constexpr int FIELDS = 4;
    Agent agents[2]{};

    Match(const uint32_t* task, const double* weights)
        : Battle(task[0], task[1], decks[0], decks.at(task[2])) {
        copy_n(weights,56,agents[seat].weights.begin());
        if (task[3]) agents[1-seat].weights = agents[seat].weights;
        agents[1-seat].style = int(task[2]);
        agents[0].preference = (task[0]>>2)&1;
        agents[1].preference = (task[0]>>5)&1;
    }

    void read(Frame& f, int t, const float* tiles) {
        if (!done()) advice[t] = agents[t].choose(game,t,game.getCurrentTick());
        observe(f,t,tiles,agents[t].style==0);
    }

    void step(const int32_t* actions) {
        int tick = game.getCurrentTick();
        for (int t : {0,1}) {
            int a = actions[t==seat ? 0 : 1];
            Action move = a<0 ? advice[t] : choices[t][a];
            if (move.card<0) continue;
            float before = game.getElixir(t);
            agents[t].commit(game,t,tick,move,false);
            history[t].record(move,move.card,tick,before,before-game.getElixir(t));
        }
        for (int i=0; i<INTERVAL && !game.isGameOver(); ++i) game.step();
    }
};

} // namespace
#include "batch_api.h"
