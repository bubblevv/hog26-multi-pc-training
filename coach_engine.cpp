// Offline experiments only. All physics, placement checks, and resource transitions
// are provided by the local, patched numerical engine.
#include "policy.inc"
#include <tuple>
using namespace december;

namespace drills {
struct Move {
    int tick=0, card=-1;
    float x=0, y=0;
    bool operator<(const Move& q) const {
        return tie(tick,card,x,y) < tie(q.tick,q.card,q.x,q.y);
    }
};
using Route = vector<Move>;
Route readRoute() {
    int n;
    if (!(cin>>n) || n<0 || n>25) throw invalid_argument("invalid route size");
    Route out(n);
    for(auto& m:out) if (!(cin>>m.tick>>m.card>>m.x>>m.y) || m.card<0 ||
        m.card>=Missing || names[m.card].empty() || m.tick<0 ||
        !(m.x>=0 && m.x<=17 && m.y>=0 && m.y<=33)) throw invalid_argument("invalid route");
    return out;
}
struct Result {
    Route plan;
    int damage=0, cost=0, leak=0, left=0, remaining=0, tick=0, firstHit=-1;
    int hp=0, friendly=0;
    double score() const {
        // A surviving hostile wave is not a clean defense. Prefer low-cost
        // holds; only break otherwise close ties by resource waste and survivors.
        return damage+ (remaining? 1500+min(3000,hp):0) + cost*16.
               + min(15., leak*.055) - min(2.,friendly/1300.) + .002*tick;
    }
    bool operator<(const Result& o) const {
        if(score()!=o.score()) return score()<o.score();
        return plan<o.plan;
    }
    void emit(int tests) const {
        cout<<"R "<<damage<<' '<<cost<<' '<<leak<<' '<<left<<' '<<remaining<<' '
            <<tick<<' '<<firstHit<<' '<<hp<<' '<<friendly<<' '<<tests;
        for(auto m:plan) cout<<' '<<m.tick<<' '<<m.card<<' '<<m.x<<' '<<m.y;
        cout<<'\n';
    }
};
int cents(double x){return int(lround(x*100));}
bool passive(int id) {return (id>=25 && id<=28) || id==99;}
int tower(const GameManager& g,int team,int i){return max(0,g.getTowerHp(team,i));}
void frame(const GameManager& g) {
    cout<<"F "<<g.getCurrentTick();
    for(int s:{0,1}) cout<<' '<<cents(g.getElixir(s));
    for(int s:{0,1}) for(int i:{0,1,2}) cout<<' '<<tower(g,s,i);
    for(int s:{0,1}) for(int c:g.getHand(s)) cout<<' '<<c;
    for(auto& u:g.getBoard().getEntities()){
        if(u->isTower() || !u->isAlive() || u->team<0 || u->team>1) continue;
        bool spell=dynamic_cast<const AreaSpell*>(u.get())!=nullptr;
        if(!u->isTargetable() && !spell && u->cardId<0) continue;
        cout<<' '<<u->id<<' '<<u->team<<' '<<u->cardId<<' '<<cents(u->position.x)
            <<' '<<cents(u->position.y)<<' '<<u->hp<<' '<<(spell?3:u->isBuilding()?2:u->isFlying?1:0);
    }
    cout<<'\n';
}

struct Trial {
    int react=5, limit=350, tests=0;
    double start=6;
    vector<int> order,enemy;
    Route wave;
    Weights w;
    vector<int> opponent() const {
        vector<int> ids;
        for(auto m:wave) if(find(ids.begin(),ids.end(),m.card)==ids.end()) ids.push_back(m.card);
        for(int c:{0,1,2,3,4,5,6,7,8,9,10,11}) if(ids.size()<8 &&
             find(ids.begin(),ids.end(),c)==ids.end()) ids.push_back(c);
        for(int i=0;i<8;i++) if(ids[i]>=115 && ids[i]<=122) {
            swap(ids[i],ids[1]); break;
        }
        checkDeck(ids);
        return ids;
    }
    Trial(const Weights& weights): w(weights) {
        if(!(cin>>start>>react>>limit) || start<0 || start>10 || react<1 || limit>850)
            throw invalid_argument("invalid drill");
        order.resize(8);
        for(int& c:order) cin>>c;
        checkDeck(order);
        wave=readRoute();
        if(wave.empty() || wave.front().tick!=0) throw invalid_argument("empty pressure");
        enemy=opponent();
    }
    GameManager initial() const {
        GameManager g(forms[0],enemy);
        g.seed(22526); g.reset(); configureTowers(g);
        g.playerAI.initializeDeck(order);
        auto e=enemy;
        // Mirror is a draw after the opener, never an opening card.
        if(find(e.begin(),e.end(),164)!=e.end()){
            e.erase(find(e.begin(),e.end(),164));
            e.insert(e.begin()+4,164);
        }
        g.playerOpponent.initializeDeck(e);
        g.setElixir(0,float(start)); g.setElixir(1,10.f);
        return g;
    }
    bool perform(GameManager& g, Player* p, int s, Move m, bool trace) const {
        float before=g.getElixir(s);
        const auto& q=s?g.playerOpponent:g.playerAI;
        auto it=find(q.hand.begin(),q.hand.end(),m.card);
        int id=m.card==164?q.lastPlayedCardId:m.card;
        if(it==q.hand.end() || q.handCooldownTicks[it-q.hand.begin()]>0 ||
            id<0 || before<info(id).cost+(m.card==164) || !legal(g,s,id,m.x,m.y)) return false;
        p[s].apply(g,s,m.tick,{{m.card,m.x,m.y,1},-1},p[1-s].read,false);
        if(trace) cout<<"E "<<m.tick<<' '<<s<<' '<<m.card<<' '<<m.x<<' '<<m.y<<' '
                      <<lround(before-g.getElixir(s))<<' '<<cents(before)<<'\n';
        return true;
    }
    // No new moves are accepted after the enemy wave is gone. Direct damage
    // spells and defensive buildings must not trigger gratuitous counterplays.
    Result simulate(const Route& plan, bool trace=false, bool baseline=false) {
        ++tests;
        GameManager g=initial();
        Player p[2]; p[0].form=0; p[0].w=w;
        size_t j=0,k=0;
        Result r;
        int quiet=0;
        double leaked=0;
        for(int t=0;t<limit && !g.isGameOver();++t) {
            if(trace && t%2==0) frame(g);
            Move mine;
            if(baseline && t>=react && (t-react)%5==0) {
                auto move=p[0].decide(g,0,t,p[1].past,0);
                if(move.play.card>=0) mine={t,move.play.card,move.play.x,move.play.y};
            } else if(!baseline && k<plan.size() && plan[k].tick==t) {
                mine=plan[k++];
                if(t<react || (!r.plan.empty() && t-r.plan.back().tick<10)) return invalid();
            }
            if(j<wave.size() && wave[j].tick==t) {
                if(!perform(g,p,1,wave[j++],trace)) throw invalid_argument("illegal pressure card "+to_string(wave[j-1].card));
            }
            if(mine.card>=0) {
                if(!perform(g,p,0,mine,trace)) return invalid();
                r.plan.push_back(mine);
            }
            leaked+=max(0.,g.getElixir(0)+1./28.-10.);
            g.step();
            r.damage=6144+2*3584-tower(g,0,0)-tower(g,0,1)-tower(g,0,2);
            if(r.damage && r.firstHit<0) r.firstHit=t+1;
            bool active=false;
            for(auto& u:g.getBoard().getEntities()) {
                if(!u->isTower() && u->team==1 && u->isAlive() && !passive(u->cardId)){
                    active=true;break;
                }
            }
            if(!active && j==wave.size()) ++quiet; else quiet=0;
            if(quiet>=3 && t>=9) break;
        }
        r.tick=g.getCurrentTick(); r.leak=cents(leaked);
        r.cost=p[0].spent; r.left=cents(g.getElixir(0));
        if(trace) frame(g);
        if(!baseline && k<plan.size()) return invalid();
        for(auto& u:g.getBoard().getEntities()) {
            if(u->isTower() || !u->isAlive() || !u->isTargetable()) continue;
            if(u->team==0) {
                if(!u->isBuilding()) r.friendly+=u->hp;
            } else if(!passive(u->cardId)) {++r.remaining; r.hp+=u->hp;}
        }
        return r;
    }
    static Result invalid(){Result r; r.damage=100000;return r;}
    // Search teacher: only cards in the four-card starting hand. In particular
    // the trial cannot use the order of the four unrevealed replacements.
    Result search(int width, const Route& priors) {
        auto idle=simulate({});
        Result best=idle;
        if(!idle.damage && !idle.remaining) return idle;
        int main=wave.front().card;
        if(wave.size()==1 && (passive(main) || (info(main).isSpell && main!=109 && main!=110 && main!=101 && main!=111))) return idle;
        int hit=idle.firstHit<0 ? 90 : idle.firstHit;
        bool left=wave[0].x<8.5;
        float x=left?3.f:14.f, mid=left?7.f:10.f, dx=left?1.f:-1.f;
        auto mirrorX=[left](float u){return left?u:17-u;};
        float tx=wave[0].x, ty=wave[0].y;
        bool pocket=ty<13;
        vector<Route> candidates;
        const int cap=width>=6 ? 3 : 2;
        vector<Result> frontier{idle};
        set<Route> visited;
        for(int depth=1;depth<=cap;++depth) {
            vector<Result> evaluated;
            for(const Result& parent:frontier) {
                int earliest=parent.plan.empty()?react:parent.plan.back().tick+10;
                if(earliest>=parent.tick || parent.damage==0 && !parent.remaining) continue;
                if(best.damage==0 && !best.remaining && parent.cost>=best.cost) continue;
                for(int slot=0;slot<4;slot++) {
                    int id=order[slot];
                    if(id==15 && main!=92 && main!=93 && main!=94 && main!=95) continue;
                    if(any_of(parent.plan.begin(),parent.plan.end(),[id](auto m){return m.card==id;})) continue;
                    int cost=parent.cost+int(info(id).cost);
                    if(best.damage==0 && !best.remaining && cost>best.cost) continue;
                    int low=max(earliest,int(ceil(28*(cost-start)+.001)));
                    if(low>=parent.tick) continue;
                    vector<pair<float,float>> places;
                    switch(id) {
                    case 25:places={{mid,11},{mid+dx,10},{mid,9},{mid-dx,11},{mid+dx,12},{x,10}}; break;
                    case 6:places={{mid,6},{x+dx*2.5f,8},{x-dx*2,9},{mid,9},{x,3},{mid+dx,4}};break;
                    case 24:case 40:case 72:
                        places={{mid,11},{x,10},{x+dx*2,9},{mid+dx,12},{x,14},{x+dx*3,6}};
                        if(pocket) places.insert(places.begin(),{{tx,ty},{x,3.5f},{x-dx*2.5f,6},{x,8.5f},{x+dx*2.5f,6}});
                        if(main==92 || main==93) places.insert(places.begin(),{{x,15},{mid,14}});
                        if(id==40) places.push_back({mid+dx*2,11});
                        break;
                    case 33:places={{x,3},{x,7},{x,10},{mid,8},{x,14}};
                        if(pocket) places.insert(places.begin(),{{tx,max(1.f,ty-1.5f)},{tx,2}});
                        break;
                    case 7:places={{x,10},{x,13},{x,16},{x,7},{mid,11},{tx,ty}}; break;
                    case 15:places={{x,15},{x-dx,15}}; break;
                    }
                    int aim=parent.firstHit>0?parent.firstHit:hit;
                    set<int> times={low,low+8,low+18,aim-13,aim-24,aim-40,aim-58};
                    if(depth>1) times.insert(earliest+30);
                    if(aim>95){times.insert(aim/2);times.insert(aim-83);}
                    if(width>=6){times.insert(low+4);times.insert(aim-7);times.insert(aim-32);}
                    auto test=[&](int t,float px,float py) {
                        if(t<low || t>=parent.tick || t>=limit || px<0 || px>17 || py<1 || py>32) return;
                        if(best.damage==0 && !best.remaining && cost>best.cost) return;
                        auto plan=parent.plan;
                        plan.push_back({t,id,px,py});
                        if(!visited.insert(plan).second) return;
                        auto r=simulate(plan);
                        if(r.damage>50000) return;
                        if(r<best) best=r;
                        evaluated.push_back(r);
                    };
                    for(const Move& prior:priors) if(prior.card==id)
                        test(max(low,prior.tick),mirrorX(prior.x),prior.y);
                    for(int t:times) for(auto [px,py]:places) test(t,px,py);
                }
            }
            if(evaluated.empty()) break;
            sort(evaluated.begin(),evaluated.end());
            frontier.clear();
            set<int> used;
            for(auto& r:evaluated) {
                if(used.insert(r.plan.back().card).second) frontier.push_back(r);
                if(int(frontier.size())>=width) break;
            }
            for(auto& r:evaluated) {
                if(int(frontier.size())>=width) break;
                if(none_of(frontier.begin(),frontier.end(),[&](const Result& z){
                    return z.plan.back().card==r.plan.back().card && abs(z.plan.back().tick-r.plan.back().tick)<7 &&
                           abs(z.plan.back().x-r.plan.back().x)+abs(z.plan.back().y-r.plan.back().y)<1.9;
                })) frontier.push_back(r);
            }
            if(!best.remaining && !best.damage && best.cost<=depth+1) break;
        }
        // Refine deployment times and adjacent tiles on the best branch.
        for(int round=0;round<(width>=6?2:1);round++) {
            for(size_t idx=0;idx<best.plan.size();idx++) {
                Route cur=best.plan;
                for(int dt:{-5,-2,0,2,5}) for(auto off:vector<pair<int,int>>{{0,0},{-1,0},{1,0},{0,1},{0,-1}}) {
                    auto plan=cur;
                    Move& m=plan[idx]; m.tick+=dt; m.x+=off.first;m.y+=off.second;
                    if(m.tick<react || m.x<0 || m.x>17 || m.y<1 || m.y>32 || !visited.insert(plan).second) continue;
                    auto r=simulate(plan);
                    if(r<best) best=r;
                }
            }
        }
        return best;
    }
};
void process(int mode,const Weights& w) {
    int trace,width;
    cin>>trace>>width;
    Trial trial(w);
    Route route=readRoute();
    Result r;
    if(mode==72) {
        r=trial.search(width,route);
        if(trace) r=trial.simulate(r.plan,true);
    } else r=trial.simulate(route,trace,mode==73);
    r.emit(trial.tests);
}
} // namespace drills
int main() {
    ios::sync_with_stdio(false);cin.tie(nullptr);
    try {
        december::teacher.load();
        Weights w{};
        for(double& a:w) if(!(cin>>a) || !isfinite(a)) throw runtime_error("missing weights");
        cout<<"ready"<<endl;
        int mode;
        while(cin>>mode) {
            if(mode>=71 && mode<=73) drills::process(mode,w);
            else throw invalid_argument("unknown task");
            cout<<flush;
        }
    } catch(const exception& e) {cerr<<e.what()<<endl; return 1;}
}
