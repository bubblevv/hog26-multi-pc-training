// A read-only card scorer. build_observer.py includes the unmodified policy
// definitions from dec_cpu.cpp, excluding its batch experiment entry point.
#include "december_policy.inc"

namespace december {
struct ObservedUnit final : Entity {
    bool structure;
    ObservedUnit(int id, int team, float x, float y, int hp, int kind, int card)
        : Entity(id,x,y,hp,team), structure(kind == 2) {
        cardId = card;
        isFlying = kind == 1;
    }
    void update(Board&) override {}
    bool isBuilding() const override { return structure; }
};

// Each frame is self-contained. Reject malformed rows without borrowing any
// fields from the following observation or retaining a previous recommendation.
struct Frame {
    istringstream in;

    template<class T> T read(T low, T high) {
        T value;
        if (!(in >> value) || !(low <= value && value <= high))
            throw invalid_argument("invalid field");
        return value;
    }

    int card(bool allowUnknown) {
        int id = read(allowUnknown ? -1 : 0, Missing-1);
        if (id >= 0 && (names[id].empty() || base[id] != id))
            throw invalid_argument("expected base ID");
        return id;
    }

    Action score(const Weights& weights) {
        Player p;
        p.w = weights;
        int tick = read(0, END_TICK-1);
        p.form = read(0, 2);
        p.lane = read(0, 1);
        double elixir = read(0., 10.);
        double enemy = read(-1., 10.);
        if (enemy == -1.) p.w[57] = 0;
        else if (enemy < 0.) throw invalid_argument("invalid enemy elixir");
        else p.read.estimate = enemy;
        p.read.at = tick;

        const auto& deck = forms[p.form];
        GameManager g(deck, deck);
        g.seed(84);
        g.reset();
        configureTowers(g);
        g.setCurrentTick(tick);
        g.setElixir(0, float(elixir));
        vector<int> hand(4);
        for (int& id : hand) {
            int observed = card(false);
            auto found = find_if(deck.begin(), deck.end(), [observed](int c){return base[c]==observed;});
            if (found == deck.end()) throw invalid_argument("card outside deck");
            id = *found;
        }
        if (!g.setHand(0, hand)) throw invalid_argument("invalid hand");
        int blocked = read(0, 15);
        for (int i=0; i<4; ++i)
            if (blocked & (1 << i)) g.playerAI.handCooldownTicks[i] = 1;
        for (int team : {0,1}) for (int slot : {1,2}) {
            int hp = read(0, 3584);
            if (!(hp ? g.setTowerHp(team,slot,hp) : g.destroyTower(team,slot)))
                throw invalid_argument("invalid tower");
        }

        Board& board = g.getBoard();
        for (int n=read(0, 100); n>0; --n) {
            int team = read(0,1);
            float x = read(0.f,17.f), y = read(0.f,33.f);
            int hp = read(1,numeric_limits<int>::max()), kind = read(0,2);
            int cid = card(true);
            board.addEntity(make_shared<ObservedUnit>(board.allocateId(),team,x,y,hp,kind,cid));
        }
        board.commitPendingEntities(tick);

        // Track deployments only. The board may contain multiple units from
        // one play and the same unit may persist for many observations.
        History other;
        for (int team : {0,1}) {
            History& h = team ? other : p.past;
            for (int n=read(0,1000); n>0; --n) {
                int t = read(max(0,h[0].tick),tick-1);
                int id = card(team==1);
                if (team==0 && hogIndex(id)>=8) throw invalid_argument("unknown own card");
                h.record(id < 0 ? Missing : id,t);
                if (team==0 && id==15) p.lastPush = t;
                if (team==1 && id>=0) {
                    if (info(id).isBuilding) p.read.building = h.plays;
                    if (info(id).isFlying) p.read.air = h.plays;
                }
            }
        }
        in >> ws;
        if (!in.eof()) throw invalid_argument("trailing fields");
        Action a = p.hog(g,0,tick,other);
        if (a.card >= 0) {
            auto slot = find(hand.begin(),hand.end(),a.card);
            if (slot == hand.end() || (blocked & (1 << (slot-hand.begin()))) ||
                info(a.card).cost > elixir || !legal(g,0,a.card,a.x,a.y) ||
                !isfinite(a.score) || a.score <= 0)
                throw invalid_argument("unsound proposal");
            a.card = base[a.card];
        }
        return a;
    }
};
} // namespace december

int main() {
    using namespace december;
    ios::sync_with_stdio(false);
    cin.tie(nullptr);
    try {
        teacher.load();
        Weights weights{};
        for (double& w : weights)
            if (!(cin >> w) || !isfinite(w)) throw runtime_error("invalid weight");
        string line;
        getline(cin,line);
        cout << setprecision(12) << "ready" << endl;
        while (getline(cin,line)) {
            try {
                Frame frame{istringstream(line)};
                Action a = frame.score(weights);
                cout << a.card << ' ' << a.x << ' ' << a.y << ' ' << a.score << endl;
            } catch (const invalid_argument&) {
                cout << "error" << endl;
            }
        }
    } catch (const exception& e) {
        cerr << e.what() << endl;
        return 1;
    }
    return 0;
}
