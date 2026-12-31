#include <memory>
#include <cstdint>
#ifdef _WIN32
#define API extern "C" __declspec(dllexport)
#else
#define API extern "C" __attribute__((visibility("default")))
#endif

namespace {
constexpr int MOVES = 49; // wait, then six placements per card
struct Frame {
    float history[10], hp[6], elixir, hand[8], next[8], lanes[2][8];
    float guide, priority, mask[MOVES], event[4], done, outcome, plays, spent, counts[8];
};

int indexOf(int card) {
    return int(find(decks[0].begin(), decks[0].end(), card) - decks[0].begin());
}

struct Record {
    array<int,4> recent{};
    array<int,8> counts{};
    Action previous;
    int lastPlay = -1000, played = 0;
    float before = 0, spent = 0;

    void record(Action move, int id, int tick, float mana, float cost) {
        spent += cost;
        if (move.card<0) return;  // activation does not cycle the hand
        before = mana;
        previous = move;
        previous.card = id;
        lastPlay = tick;
        ++played;
        int idx = indexOf(id);
        if (idx<8) ++counts[idx];
        recent = {idx+1,recent[0],recent[1],recent[2]};
    }
};

struct Battle {
    int seat;
    GameManager game;
    Record history[2];
    Action advice[2], choices[2][MOVES];

    Battle(unsigned seed, int s, const vector<int>& mine, const vector<int>& other)
        : seat(s), game(s ? other : mine, s ? mine : other,
                        TowerTroopType::TowerPrincess, TowerTroopType::TowerPrincess) {
        game.seed(seed);
        game.reset();
        configureTowers(game);
    }

    bool done() const { return game.isGameOver() || game.getCurrentTick() >= END_TICK; }

    void observe(Frame& f, int t, const float* tiles, bool specialist, bool locked=false) {
        f = {};
        auto& me = history[t];
        int tick = game.getCurrentTick();
        f.history[0] = float(tick);
        for (int i=0; i<4; ++i) f.history[i+1] = float(me.recent[i]);
        f.history[5] = float(me.lastPlay);
        f.history[6] = me.previous.x;
        f.history[7] = float(history[1-t].previous.card);
        f.history[8] = float(history[1-t].lastPlay);
        f.history[9] = history[1-t].previous.x;
        for (int i=0; i<6; ++i)
            f.hp[i] = float(max(0, game.getTowerHp(i<3 ? t : 1-t, i%3)));
        f.elixir = game.getElixir(t);
        f.plays = float(me.played);
        f.spent = float(me.spent);
        for (int i=0; i<8; ++i) f.counts[i] = float(me.counts[i]);
        f.event[0] = float(me.previous.card);
        f.event[1] = me.previous.x;
        f.event[2] = me.previous.y;
        f.event[3] = me.before;
        if (done()) {
            int loser = game.isGameOver() ? game.getLoserTeam()
                : TimeoutRules::resolve(game.getBoard()).loserTeam;
            f.done = 1;
            f.outcome = loser==-1 ? 0.f : (loser==t ? -1.f : 1.f);
            return;
        }

        if (!specialist) return;
        f.mask[0] = 1;
        const auto& player = t ? game.playerOpponent : game.playerAI;
        int next = indexOf(baseCard(player.deckQueue.front()));
        if (next>=8) throw runtime_error("Invalid specialist deck");
        f.next[next] = 1;
        for (const auto& u : game.getBoard().getEntities()) {
            if (!u->isAlive() || u->isTower() || !u->isTargetable()) continue;
            float y = localY(t,u->position.y);
            auto& lane = f.lanes[u->position.x >= ArenaLayout::CENTER_X];
            float hp = min(1.5f, u->hp/1400.f);
            if (u->team==t) {
                lane[u->isBuilding() ? 0 : y<16.5f ? 1 : 2] += hp;
            } else if (u->isBuilding()) {
                lane[3] += hp;
            } else {
                lane[4] += hp;
                if (y<=21) {
                    if (u->isFlying) lane[5] += hp;
                    lane[6] += .2f;
                    lane[7] = max(lane[7], (22-y)/16);
                }
            }
        }
        for (int slot=0; slot<4; ++slot) {
            int id = player.hand[slot], card = indexOf(baseCard(id));
            if (card>=8) throw runtime_error("Invalid specialist hand");
            bool ready = player.handCooldownTicks[slot]==0;
            f.hand[card] = ready ? 1.f : .5f;
            if (locked || !ready || f.elixir<info(id).cost || tick-me.lastPlay<10) continue;
            // Snap the guide to the closest slot, keeping its exact placement
            // (e.g. fireball on a moving target) available as a legal action.
            int nearest = -1;
            float distance = 1e6f;
            for (int i=card*6; i<card*6+6; ++i) {
                float x = tiles[2*i], y = localY(t,tiles[2*i+1]);
                if (legal(game,t,id,x,y)) {
                    choices[t][1+i] = {id,x,y};
                    f.mask[1+i] = 1;
                }
                if (advice[t].card==id) {
                    float dx = x-advice[t].x, dy = y-advice[t].y;
                    float dist = dx*dx+dy*dy;
                    if (dist<distance) { distance = dist; nearest = 1+i; }
                }
            }
            if (nearest>=0) {
                choices[t][nearest] = advice[t];
                f.mask[nearest] = 1;
                f.guide = float(nearest);
                f.priority = float(advice[t].score);
            }
        }
    }

};
} // namespace
