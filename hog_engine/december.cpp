// Optional adapter for the existing healing-corrected local December scenario.
#include "policy.inc"
namespace { int baseCard(int id) { return december::base[id]; } }
#include "observation.h"

namespace {
using namespace december;

// On a quiet, full-elixir opening, keep both spells and the building in hand.
Action opener(const GameManager& g, int t, Action best) {
    if (best.card>=0 && !info(best.card).isBuilding && !info(best.card).isSpell) return best;
    const auto& player = t ? g.playerOpponent : g.playerAI;
    for (int prefer : {24,72,40,15,6}) for (int i=0; i<4; ++i) {
        int id = player.hand[i];
        if (baseCard(id)!=prefer || player.handCooldownTicks[i]) continue;
        float x = prefer==24 ? 7.f : 3.f;
        float y = localY(t,prefer==15 || prefer==72 ? 15.f : 3.f);
        if (legal(g,t,id,x,y)) return {id,x,y,1.};
    }
    return {};
}

struct Match : Battle {
    static constexpr int FIELDS = 16;
    Player players[2];
    Choice plan[2], pending;
    int style, lag, hold, due = -1;
    bool tracing, active[2];
    ostringstream log;

    Match(const uint32_t* task, const double* weights)
        : Battle(task[0], task[1], forms[task[2]], vector<int>(task+3,task+11)),
          style(task[0]&1), lag(task[11]), hold(int(task[12])-1), tracing(task[13]!=0) {
        vector<int> opponent(task+3,task+11);
        checkDeck(opponent);
        players[seat].form = int(task[2]);
        for (int i=0; i<3; ++i) if (opponent==forms[i]) players[1-seat].form = i;
        for (int i : {0,1}) {
            int t = i^seat;
            copy_n(weights+i*64,64,players[t].w.begin());
            players[t].lane = (task[0]>>(t ? 5 : 2))&1;
            active[t] = task[14+i]!=0;
        }
        if (tracing) frame();
    }

    void frame() {
        log<<"F "<<game.getCurrentTick();
        for (int t : {seat,1-seat}) log<<' '<<lround(100*game.getElixir(t));
        for (int t : {seat,1-seat}) for (int i=0; i<3; ++i) log<<' '<<max(0,game.getTowerHp(t,i));
        for (int t : {seat,1-seat}) for (int id : game.getHand(t)) log<<' '<<id;
        log<<'\n';
    }

    bool paused(int tick) const { return hold>=0 && tick>=hold && tick<hold+20; }

    void read(Frame& f, int t, const float* tiles) {
        int tick = game.getCurrentTick();
        auto& me = players[t];
        bool blocked = t==seat && (due>=0 || paused(tick));
        plan[t] = {};
        if (!done() && !blocked) {
            plan[t] = me.decide(game,t,tick,players[1-t].past,style);
            if (active[t] && me.form>=0 && !me.past.plays && !players[1-t].past.plays &&
                    game.getElixir(t)>=9.999f)
                plan[t].play = opener(game,t,plan[t].play);
        }
        advice[t] = plan[t].play;
        observe(f,t,tiles,me.form>=0,blocked || plan[t].ability>=0);
    }

    void apply(int t, Choice move) {
        int tick = game.getCurrentTick(), id = move.play.card;
        if (id<0 && move.ability<0) return;
        float mana = game.getElixir(t);
        if (t==seat && lag && id>=0 && !legal(game,t,id,move.play.x,move.play.y)) return;
        players[t].apply(game,t,tick,move,players[1-t].read,false);
        float cost = mana-game.getElixir(t);
        if (cost<=0) return;
        history[t].record(move.play,id<0 ? -1 : baseCard(id),tick,mana,cost);
        if (tracing)
            log<<"E "<<tick<<' '<<(t^seat)<<' '<<id<<' '<<move.play.x<<' '
               <<localY(seat,move.play.y)<<' '<<lround(cost)<<' '<<lround(100*mana)
               <<' '<<move.ability<<'\n';
    }

    void step(const int32_t* actions) {
        int start = game.getCurrentTick();
        for (int t : {0,1}) {
            int a = actions[t^seat];
            if (a>=0 && plan[t].ability<0) plan[t].play = choices[t][a];
        }
        if (due<0 && (plan[seat].play.card>=0 || plan[seat].ability>=0)) {
            pending = plan[seat];
            due = start+lag;
        }
        for (int i=0; i<INTERVAL && !game.isGameOver(); ++i) {
            int tick = game.getCurrentTick();
            for (int t : {0,1}) {
                if (t!=seat && !i) apply(t,plan[t]);
                if (t==seat && tick==due) {
                    if (!paused(tick)) apply(t,pending);
                    due = -1;
                }
            }
            game.step();
            if (tracing && (game.getCurrentTick()%2==0 || done())) frame();
        }
    }
};
}

#include "batch_api.h"

API int load_teacher(const char* data) {
    istringstream source(data);
    auto old = cin.rdbuf(source.rdbuf());
    bool ok = true;
    try { december::teacher.load(); }
    catch (...) { ok = false; }
    cin.rdbuf(old);
    return ok;
}

API const char* trace_log(Batch* b) {
    static thread_local string data;
    data = b->games.at(0)->log.str();
    return data.c_str();
}

API int opening(const int32_t* cards, const double* weights) {
    try {
        GameManager game(december::forms[0],december::forms[0]);
        game.seed(42);
        game.reset();
        configureTowers(game);
        game.setElixir(0,10);
        if (!game.setHand(0,vector<int>(cards,cards+4))) return -1;
        december::Player p;
        p.form = 0;
        copy_n(weights,64,p.w.begin());
        return opener(game,0,p.decide(game,0,140,{},0).play).card;
    } catch (...) { return -1; }
}
