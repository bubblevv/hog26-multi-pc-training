// Headless numerical policy experiments. Reuse the exact generation-84 scorer.
#ifdef _MSC_VER
#pragma warning(push)
#pragma warning(disable:4715)
#endif
#define main unused_legacy_main
#include "hog_cpu.cpp"
#undef main
#ifdef _MSC_VER
#pragma warning(pop)
#endif
#include <iomanip>
#include <set>
#include <numeric>
#include <map>

namespace december {
using Weights = array<double,64>;
using Eight = array<double,8>;
constexpr int Missing=CARD_ID_COUNT;
int base[Missing+1];
string names[Missing+1], setup[3];
vector<int> forms[3];
double cyclePenalty;
int hogIndex(int id) {
    return int(find(decks[0].begin(),decks[0].end(),id)-decks[0].begin());
}
void checkDeck(const vector<int>& d) {
    if (!validateDeckSlots(d).empty()) throw invalid_argument("invalid deck slots");
    set<int> seen;
    for(int id:d) if (id<0 || id>=Missing || names[id].empty() || !seen.insert(base[id]).second)
        throw invalid_argument("invalid base card");
}
struct Recent {
    int id=Missing, tick=-10000;
};
struct History {
    array<Recent,8> events{};
    int plays=0;
    void record(int id,int tick) {
        for(int i=7;i>0;--i) events[i]=events[i-1];
        events[0]={id,tick};
        ++plays;
    }
    Recent operator[](int i) const {return events[i];}
};

// Tabulate the same categorical weights as teacher.features. Set up once, then
// inference needs no dynamic strings or model files during a simulation.
struct Teacher {
    Eight all{}, deck[3]{}, phase[6]{}, gap[11]{}, pace[6][11]{}, lastgap[9][11]{},
          pair[9][9]{}, enemy[Missing+1]{}, age[Missing+1][7]{}, older[Missing+1]{},
          reply[9][Missing+1]{}, own[8][9]{};
    void load() {
        int n;
        if (!(cin>>n) || n<8 || n>Missing) throw runtime_error("bad catalog");
        for(int i=0;i<n;i++) {
            int id,b;
            string key;
            if (!(cin>>id>>b>>key) || id<0 || id>=Missing || b<0 || b>=Missing
                || !names[id].empty() || !CardRegistry::getInstance().getCard(id))
                throw runtime_error("catalog mismatch");
            base[id]=b; names[id]=key;
        }
        names[Missing]="-";
        for(int i=0;i<3;i++) {
            forms[i].resize(8); cin>>setup[i];
            for(int& id:forms[i]) cin>>id;
            checkDeck(forms[i]);
            for (int id:forms[i]) if(hogIndex(base[id])>=8 || info(id).cost!=info(base[id]).cost)
                throw runtime_error("setup mismatch");
        }
        if(!(cin>>n>>cyclePenalty) || n<1 || n>100000) throw runtime_error("bad model");
        unordered_map<string,Eight> model;
        for(int i=0;i<n;++i) {
            string key; cin>>key;
            for(double& w:model[key]) if(!(cin>>w) || !isfinite(w)) throw runtime_error("bad logit");
        }
        all=model["all"];
        for(int i=0;i<3;i++) deck[i]=model["deck:"+setup[i]];
        for(int p=0;p<6;++p) {
            phase[p]=model["phase:"+to_string(p)];
            for(int g=0;g<11;g++) pace[p][g]=model["pace:"+to_string(p)+"/"+to_string(g)];
        }
        for(int g=0;g<11;g++) gap[g]=model["gap:"+to_string(g)];
        auto key=[](int i){return i==8?string("-"):names[decks[0][i]];};
        for(int i=0;i<9;i++) {
            for(int g=0;g<11;g++) lastgap[i][g]=model["lastgap:"+key(i)+"/"+to_string(g)];
            for(int j=0;j<9;j++) pair[i][j]=model["pair:"+key(i)+"/"+key(j)];
            for(int j=0;j<8;j++) own[j][i]=model["own"+to_string(j)+":"+key(i)];
        }
        for(int i=0;i<=Missing;i++) if(!names[i].empty()) {
            enemy[i]=model["enemy:"+names[i]];
            older[i]=model["older:"+names[i]];
            for(int j=0;j<7;j++) age[i][j]=model["age:"+names[i]+"/"+to_string(j)];
            for(int j=0;j<9;j++) reply[j][i]=model["reply:"+key(j)+"/"+names[i]];
        }
    }

    Eight logits(int form,int t,const History& a,const History& b,bool mask) const {
        static constexpr int phases[]={800,1800,2400,3600,4800};
        static constexpr int gaps[]={8,20,35,50,70,85,110,150,200,280};
        static constexpr int ages[]={8,20,40,70,100};
        int p=int(upper_bound(begin(phases),end(phases),2*t)-phases);
        int g=int(upper_bound(begin(gaps),end(gaps),2*(a.plays?t-a[0].tick:t))-gaps);
        int e=t-b[0].tick<=50?b[0].id:Missing;
        int prev=t-b[1].tick<=100?b[1].id:Missing;
        int time=b.plays?int(upper_bound(begin(ages),end(ages),2*(t-b[0].tick))-ages):6;
        int last=hogIndex(a[0].id), second=hogIndex(a[1].id);
        Eight out=all;
        auto add=[&](const Eight& x){for(int j=0;j<8;j++) out[j]+=x[j];};
        add(deck[form]); add(phase[p]); add(gap[g]); add(pace[p][g]);
        add(lastgap[last][g]); add(pair[second][last]); add(enemy[e]);
        add(age[e][time]); add(older[prev]); add(reply[last][e]);
        unsigned blocked=0;
        for(int j=0;j<8;j++) {
            int k=hogIndex(a[j].id);
            add(own[j][k]);
            if(j<4) blocked|=1u<<k;
        }
        // In real simulation the engine itself deals legal cards; never
        // penalise a physically available card on the basis of a guess.
        if(mask) for(int j=0;j<8;j++) if(blocked & (1u<<j)) out[j]-=cyclePenalty;
        return out;
    }
} teacher;

void probability() {
    int f,t;
    if(!(cin>>f>>t) || f<0 || f>=3) throw runtime_error("bad query");
    History h[2];
    for(auto& seq:h) {
        int n; if(!(cin>>n) || n<0 || n>1000) throw runtime_error("invalid history");
        for (int i=0;i<n;i++) {
            int tick,c;
            if(!(cin>>tick>>c) || c<0 || c>=Missing || names[c].empty() || tick>=t || tick<seq[0].tick)
                throw runtime_error("bad historical observation");
            seq.record(base[c],tick);
        }
    }
    auto values=teacher.logits(f,t,h[0],h[1],true);
    double peak=*max_element(values.begin(),values.end()), norm=0;
    for(double& v:values) {v=exp(v-peak);norm+=v;}
    for(double v:values) cout<<setprecision(13)<<v/norm<<' ';
    cout<<endl;
}

// A player only observes earlier deployments and activations, never the
// opponent's hand, queue, future choices or true elixir. Track those costs.
struct Readout {
    double estimate=6.;
    int at=0,building=-100,air=-100;
    void regen(int t) {
        auto ticks=[](int n){return n+max(0,n-1199)+max(0,n-2399);};
        estimate=min(10.,estimate+(ticks(t)-ticks(at))/28.);
        at=t;
    }
    void observe(int id,int t,double cost,int count) {
        regen(t); estimate=max(0.,estimate-cost);
        if(id>=0) {
            if(info(id).isBuilding) building=count;
            if(info(id).isFlying) air=count;
        }
    }
};

struct Choice {
    Action play{};
    int ability=-1;
};

int towerDamage(int card) {
    // Level-11 spell damage multiplied by the percentages in game_data.
    switch(card) {
        case 3:return 25; case 7:return 158; case 29:return 48;
        case 30:return 342; case 31:return 264; case 32:return 21;
        case 33:return 35; case 100:return 45;
        // Fixed estimates for unlisted effects; all contestants share them.
        case 102:return 10; case 103:return 54; case 105:return 30; case 106:return 35;
        default:return -1;
    }
}

struct Player {
    Weights w{};
    int form=-1, lane=0, lastPush=-1000;
    History past;
    Readout read;
    int abilities=0,evolutions=0,abilityCost=0,spent=0;
    array<int,8> counts{};

    int skill(const GameManager& g,int team) const {
        const auto& p=team?g.playerOpponent:g.playerAI;
        for(int slot:{1,2}) {
            auto it=p.championSlots.find(slot);
            if(it==p.championSlots.end() || !g.isChampionAbilityReady(team,slot)) continue;
            auto& entities=g.getBoard().getEntities();
            auto unit=find_if(entities.begin(),entities.end(),[&](auto& u) {
                return u->id==it->second.trackedEntityId && u->isAlive();});
            if(unit==entities.end()) return slot; // confirmed post-death readiness
            auto& c=*unit;
            double pressure=0;
            for(auto& u:entities) {
                if(!u->isAlive() || u->team==team || !u->isTargetable()) continue;
                double distance=c->position.distanceTo(u->position);
                if(distance>(c->cardId==175?4.:6.)) continue;
                pressure+=u->isTower()?.88:min(1.4,.35+u->hp/1100.);
            }
            if (pressure >= (form>=0?.8+.27*w[61]:.56)) return slot;
        }
        return -1;
    }

    Action hog(GameManager& g,int team,int tick,const History& other) {
        Agent a{};
        copy_n(w.begin(),56,a.weights.begin());
        a.preference=lane; a.lastPush=lastPush; a.lastPlay=past[0].tick;
        auto& player=team?g.playerOpponent:g.playerAI;
        auto& hand=player.hand;
        // Pass the underlying base IDs to the unchanged 56-weight scorer.
        // Restore the actual IDs before the engine makes a deployment.
        array<int,4> real{};
        for(int i=0;i<4;i++) {real[i]=hand[i]; hand[i]=base[hand[i]];}
        if(w[56]!=0) {
            auto z=teacher.logits(form,tick,past,other,false);
            double mean=accumulate(z.begin(),z.end(),0.)/8;
            for(int i=0;i<8;i++)
                a.weights[5*i]+=w[56]*clamp(z[i]-mean,-2.25,2.25);
        }
        read.regen(tick);
        double lead=clamp((player.elixir-read.estimate)/3.,-1.,1.);
        a.weights[0]+=w[57]*lead;
        if(other.plays-read.building<4) a.weights[0]+=w[58];
        if(other.plays-read.air<4) a.weights[5]+=w[59];
        int hp=5000;
        for(int j:{1,2}) {
            int v=g.getTowerHp(1-team,j);
            if(v>0) hp=min(hp,v);
        }
        if (hp<=158) a.weights[30]+=w[62];
        if (hp<=35) a.weights[35]+=w[62]*2;
        double wave=0;
        for(const auto& u:g.getBoard().getEntities()) {
            if(!u->isAlive() || !u->isTargetable() || u->team==team || u->isTower() || u->isBuilding()) continue;
            float y=localY(team,u->position.y);
            if(y>19) continue;
            if(u->isFlying) a.weights[5]+=w[59]*.42;
            if(y<14 && (u->cardId==15 || u->cardId==82 || u->hp>1400)) a.weights[15]+=w[60];
            if(y<16) wave+=.45;
        }
        if(wave>1.2) {a.weights[30]+=w[63];a.weights[35]+=.45*w[63];}
        Action action=a.choose(g,team,tick);
        for(int i=0;i<4;i++) {
            if(hand[i]==action.card) action.card=real[i];
            hand[i]=real[i];
        }
        return action;
    }

    // A fixed, publicly observable heuristic for arbitrary decks. Two styles
    // prioritize defensive trades or bridge pressure. Never fitted to outcomes.
    Action opponent(const GameManager& g,int team,int tick,unsigned style) const {
        const auto& player=team?g.playerOpponent:g.playerAI;
        double e=player.elixir;
        Lane s[2];
        for(int j:{0,1}) s[j].hp=max(0,g.getTowerHp(1-team,j+1));
        for(const auto& u:g.getBoard().getEntities()) {
            if(!u->isAlive() || !u->isTargetable() || u->isTower()) continue;
            auto& a=s[u->position.x>=ArenaLayout::CENTER_X];
            float y=localY(team,u->position.y);
            double v=min(2.,.2+u->hp/920.);
            if(u->team==team) {
                if(u->isBuilding()) a.ownTowerDefense=true;
                else if(y>7 && y<27) a.friends+=v;
            } else if(u->isBuilding()) a.nearestBuilding=min(a.nearestBuilding,y);
            else if(y<22) {
                if(y<a.nearY) {a.nearY=y;a.nearX=u->position.x;}
                v*=y>16?.45:1.;
                a.enemy+=v;
                if(u->isFlying) a.air+=v;
                if(u->hp>1250 || u->cardId==15) a.tank+=v;
                if(!u->isFlying && y<19) ++a.swarm;
            }
        }
        Action best;
        for(int slot=0;slot<4;slot++) {
            int id=player.hand[slot];
            int actual=id==164?player.lastPlayedCardId:id;
            if(actual<0 || player.handCooldownTicks[slot]>0) continue;
            auto& def=info(actual);
            int c=base[actual];
            double cost=def.cost+(id==164);
            if(e<cost) continue;
            for(int k:{0,1}) {
                auto& a=s[k]; auto& b=s[1-k];
                float x=k?14.f:3.f, mid=k?10.f:7.f, px=x, py=15;
                double need=clamp(a.enemy-.32*a.friends-.6*a.ownTowerDefense,0.,2.);
                double push=.18*(lane==k)+.65*min(2.,a.friends)
                    +.9*clamp((b.hp-a.hp)/1200.,-1.,1.)-2.4*(a.hp==0);
                double bank=.5*(e-6.)+1.7*(e>=9.7)-.34*max(0.,2.5-(e-cost));
                double score=bank+.45*push+1.8*need-.65;
                float front=clamp(a.nearY-2,4.f,14.f);
                if(c==99) {score=bank-.7-a.enemy-b.enemy;px=mid;py=4;}
                else if(c==92 || c==93) {score=bank+.6+push;py=14;px=k?12.f:5.f;}
                else if(def.isBuilding) {
                    score=-2.1+.17*(e-6)+2.4*need+min(1.,a.tank)-3.*a.ownTowerDefense;
                    px=mid;py=11;
                } else if(c==109 || c==110 || def.deployAnywhere) {
                    score=bank+1.+push-.36*b.enemy;
                    py=c==109?27.f:25.f;
                    if(def.deployAnywhere) px+=k?1.f:-1.f;
                } else if(c==33 || c==101) {
                    score=bank-.95+1.05*min(a.swarm,4)+.3*push;
                    py=a.swarm?front:(c==33?16.f:15.f);
                } else if(c==108 || c==114 || c==107) {
                    score=bank-1.65+.88*a.friends+.54*push;
                    py=c==107?26.f:20.f;
                } else if(c==111) {
                    score=bank-2+1.95*need;px=need>0?a.nearX:x;py=front;
                } else if(def.isSpell) {
                    score=bank-1.35+.67*push+1.36*(a.swarm>=2)+min(1.,a.air)
                          +6.*(a.hp && a.hp<=towerDamage(c));
                    py=27;
                    if(a.swarm>=2 || a.air>.65 || (c==104 && need>.7)) {
                        px=a.nearX; py=max(1.f,a.nearY-1.f);
                    } else if(c==103 && a.nearestBuilding<26) {px=mid;py=a.nearestBuilding;score+=1.8;}
                } else if(c==2 || c==15 || c==18 || c==19 || c==45 || (c>=81 && c<=91)) {
                    score=bank+.95+.36*style+push-.55*min(2.,b.enemy)-.35*need;
                    if(cost>=6 && a.friends<.3) py=4;
                } else {
                    if(c==77) {px=mid;py=11;score+=.7;}
                    else if(need>.2) py=(c==6 || c==67 || c==71 || c==64 || c==11 || c==118)?9.f:front;
                    else if(cost>4) py=4;
                    if(c==48 && need>.4) {py=clamp(a.nearY,4.f,14.f);px=a.nearX;score+=1.4;}
                }
                if(id==164) score-=.3;
                if(score>best.score && legal(g,team,actual,px,localY(team,py)))
                    best={id,px,localY(team,py),score};
            }
        }
        return best;
    }
    Choice decide(GameManager& g,int team,int tick,const History& other,unsigned style) {
        if(g.getElixir(team)<1 || tick-past[0].tick<10) return {};
        int slot=skill(g,team);
        if(slot>=0) return {{},slot};
        return {form<0?opponent(g,team,tick,style):hog(g,team,tick,other),-1};
    }
    void apply(GameManager& g,int team,int tick,Choice choice,Readout& observer,bool trace) {
        int id=choice.play.card;
        if(id<0 && choice.ability<0) return;
        auto& state=team?g.playerOpponent:g.playerAI;
        double before=state.elixir;
        bool active=choice.ability>=0, evo=false;
        int seen=-1;
        if(active) {
            if(!g.activateChampionAbility(team,choice.ability)) return;
            ++abilities;
        } else {
            int played=id==164?state.lastPlayedCardId:id;
            seen=base[played];
            auto it=state.evolutionState.find(id);
            evo=it!=state.evolutionState.end() && it->second.cyclesUntilEvolved==0;
            size_t start=g.getBoard().pendingEntityCount();
            if(!g.playCard(team,id,choice.play.x,choice.play.y)) throw runtime_error("illegal deployment");
            int damage=towerDamage(seen);
            if(damage>=0) for(size_t i=start;i<g.getBoard().pendingEntityCount();i++) {
                auto s=dynamic_pointer_cast<AreaSpell>(g.getBoard().getPendingEntity(i));
                if(s && s->cardId==seen) s->crownTowerDamage=damage;
            }
            if(evo) ++evolutions;
            if(seen==15) lastPush=tick;
            if(form>=0) ++counts.at(hogIndex(seen));
            past.record(base[id],tick);
        }
        int cost=int(round(before-state.elixir));
        spent+=cost;
        if(active) abilityCost+=cost;
        observer.observe(seen,tick,cost,past.plays);
        if(trace) cout<<"@ "<<tick<<' '<<team<<' '<<id<<' '<<choice.play.x<<' '<<choice.play.y
                      <<' '<<before<<' '<<cost<<' '<<evo<<' '<<choice.ability<<'\n';
    }
};

void run(unsigned seed,int seat,int form,const vector<int>& opponent,const Weights& w,const Weights& rival,bool trace) {
    if((seat!=0 && seat!=1) || form<0 || form>=3) throw runtime_error("invalid game");
    checkDeck(opponent);
    const auto& own=forms[form];
    GameManager g(seat?opponent:own,seat?own:opponent,TowerTroopType::TowerPrincess,TowerTroopType::TowerPrincess);
    g.seed(seed);g.reset();configureTowers(g);
    Player p[2];
    p[seat].form=form; p[seat].w=w;
    for(int i=0;i<3;i++) if(opponent==forms[i]) p[1-seat].form=i;
    p[1-seat].w=rival;
    p[0].lane=(seed>>2)&1; p[1].lane=(seed>>5)&1;
    for(int t=0;t<END_TICK && !g.isGameOver();t++) {
        if(t%INTERVAL==0) {
            auto x=p[0].decide(g,0,t,p[1].past,seed&1);
            auto y=p[1].decide(g,1,t,p[0].past,seed&1);
            p[0].apply(g,0,t,x,p[1].read,trace);
            p[1].apply(g,1,t,y,p[0].read,trace);
        }
        g.step();
    }
    int loser=g.isGameOver()?g.getLoserTeam():TimeoutRules::resolve(g.getBoard()).loserTeam;
    auto c=MatchRules::census(g.getBoard());
    cout<<(loser==-1?0:loser==seat?-1:1)<<' '<<g.getCurrentTick();
    for(int t:{seat,1-seat}) {
        cout<<' '<<c.alive[t]<<' '<<p[t].past.plays<<' '<<p[t].spent;
        for(int i=0;i<3;i++) cout<<' '<<max(0,g.getTowerHp(t,i));
    }
    for(int n:p[seat].counts) cout<<' '<<n;
    for(int t:{seat,1-seat}) cout<<' '<<p[t].abilities<<' '<<p[t].evolutions<<' '<<p[t].abilityCost;
    cout<<'\n';
}
} // namespace december

int main() {
    using namespace december;
    ios::sync_with_stdio(false);cin.tie(nullptr);
    try {
        teacher.load();
        cout<<"ready"<<endl;
        int n;
        while(cin>>n) {
            if(n==-1) {probability();continue;}
            if(n<1 || n>128) throw runtime_error("bad batch");
            Weights a{},b{};
            for(auto p:{&a,&b}) for(auto& v:*p)
                if(!(cin>>v) || !isfinite(v)) throw runtime_error("invalid coefficient");
            while(n--) {
                unsigned seed;
                int seat,form,trace;
                vector<int> enemy(8);
                cin>>seed>>seat>>form;
                for(int& id:enemy) cin>>id;
                if(!(cin>>trace)) throw runtime_error("bad job");
                run(seed,seat,form,enemy,a,b,trace!=0);
            }
            cout<<flush;
        }
    } catch(const exception& e) {
        cerr<<e.what()<<endl;
        return 1;
    }
    return 0;
}
