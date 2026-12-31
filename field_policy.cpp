// Score a single observed position with the exact training policy. Keep the
// original source byte-identical: arena.load_policy checks its fingerprint.
#ifdef _MSC_VER
#pragma warning(push)
// Only the unused, renamed C++ main has an implicit return at its end.
#pragma warning(disable:4715)
#endif
#define main hog_offline_main
#include "hog_cpu.cpp"
#undef main
#ifdef _MSC_VER
#pragma warning(pop)
#endif

struct Observation : Entity {
    bool structure;
    Observation(int id, int team, float x, float y, int hp, int kind)
        : Entity(id,x,y,hp,team), structure(kind == 2) {
        isFlying = kind == 1;
    }
    void update(Board&) override {}
    bool isBuilding() const override { return structure; }
};

int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);
    try {
        Policy weights{};
        for (auto& w : weights) {
            if (!(cin >> w) || !isfinite(w)) throw runtime_error("invalid weights");
        }
        GameManager g(decks[0],decks[0]);
        g.seed(84);
        cout << "ready" << endl;
        int tick, last, push, lane;
        double elixir;
        while (cin >> tick >> last >> push >> lane >> elixir) {
            g.reset();
            configureTowers(g);
            vector<int> hand(4);
            int block;
            for (auto& c : hand) cin >> c;
            if (!(cin >> block) || block < 0 || block > 15) throw runtime_error("bad slot mask");
            if (!g.setHand(0,hand)) throw runtime_error("invalid hand");
            for (int i=0; i<4; ++i) if (block & (1<<i)) g.playerAI.handCooldownTicks[i] = 1;
            g.setElixir(0,float(elixir));
            for (int t : {0,1}) for (int slot : {1,2}) {
                int hp;
                if (!(cin >> hp) || hp < 0 || hp > 3584) throw runtime_error("invalid tower");
                if (hp == 0) g.destroyTower(t,slot);
                else if (!g.setTowerHp(t,slot,hp)) throw runtime_error("bad hp");
            }
            int n;
            if (!(cin >> n) || n < 0 || n > 100) throw runtime_error("invalid count");
            Board& board = g.getBoard();
            for (int i=0; i<n; ++i) {
                int t,hp,kind;
                float x,y;
                if (!(cin >> t >> x >> y >> hp >> kind) || (t!=0 && t!=1)
                    || hp<=0 || kind<0 || kind>2 || !(0<=x && x<=17 && 0<=y && y<=33))
                    throw runtime_error("invalid marker");
                board.addEntity(make_shared<Observation>(board.allocateId(),t,x,y,hp,kind));
            }
            board.commitPendingEntities(tick);
            Agent agent{weights,0,lane,push,last};
            Action a=agent.choose(g,0,tick);
            cout << a.card << ' ' << a.x << ' ' << a.y << ' ' << a.score << endl;
        }
    } catch (const exception& e) {
        cerr << e.what() << endl;
        return 1;
    }
    return 0;
}
