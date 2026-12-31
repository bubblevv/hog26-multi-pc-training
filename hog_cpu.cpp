// A policy client of itzik123/ClashRoyaleAi. No game graphics, network or emulator.
#include "GameManager.h"
#include "TimeoutRules.h"
#include <array>
#include <cmath>
#include <iostream>
#include <sstream>
#include <stdexcept>
#include <string>

using namespace std;
using Policy = array<double, 56>;
// Index 0 is our policy's deck. Others are fixed challenge decks.
const vector<vector<int>> decks{
    {15, 6, 40, 25, 24, 72, 7, 33},        // 2.6
    {77, 82, 67, 97, 101, 75, 7, 24},      // Recruits + Royal Hogs variant
    {2, 5, 6, 9, 41, 71, 7, 29},           // Giant
    {109, 61, 112, 0, 28, 30, 33, 72},     // Log Bait
    {18, 44, 76, 6, 25, 7, 33, 75},        // Royal Giant
    {13, 15, 10, 41, 6, 7, 29, 24}         // P.E.K.K.A + Hog
};
constexpr int END_TICK = 3000;
constexpr int INTERVAL = 5;
struct Action {
    int card = -1;
    float x = 0, y = 0;
    double score = 0;
};
struct Lane {
    int hp = 0, ours = 0, swarm = 0;
    float nearY = 34, nearX = 0, nearestBuilding = 34;
    double enemy = 0, friends = 0, air = 0, tank = 0;
    bool ownTowerDefense = false;
};
float localY(int team, float y) { return team ? ArenaLayout::mirrorY(y) : y; }
const CardDefinition& info(int id) {
    auto ptr = CardRegistry::getInstance().getCard(id);
    if (!ptr) throw runtime_error("unknown card");
    return *ptr;
}
bool legal(const GameManager& g, int t, int id, float x, float y) {
    auto& d = info(id);
    return g.isValidPlacement(t, x, y, d.isSpell, d.placementRadius,
                              d.deployAnywhere, d.rollRange > 0, d.castOwnSideOnly);
}

// Scenario for both sides. Crown modifiers follow the public RoyaleAPI
// numerical tables (see README); apply to the engine's own base damages.
void configureTowers(GameManager& g) {
    for (int t : {0,1}) {
        if (!g.setTowerStats(t,0,6144,128,10) || !g.setTowerStats(t,1,3584,128,8)
            || !g.setTowerStats(t,2,3584,128,8)) throw runtime_error("missing tower");
    }
}
void deploy(GameManager& g, int t, int id, float x, float y) {
    size_t start=g.getBoard().pendingEntityCount();
    if (!g.playCard(t,id,x,y)) throw runtime_error("illegal play");
    int tower = id==7 ? 207 : id==33 ? 54 : id==30 ? 371 : id==29 ? 58 : -1;
    if (tower<0) return;
    for (size_t i=start;i<g.getBoard().pendingEntityCount();++i) {
        auto spell=dynamic_pointer_cast<AreaSpell>(g.getBoard().getPendingEntity(i));
        if (spell && spell->cardId==id) { spell->crownTowerDamage=tower; return; }
    }
    throw runtime_error("missing spell");
}

void checkScenario() {
    for (int t : {0,1}) for (int id : {7,33,30,29,15}) {
        auto testDeck=decks[0];
        if (id==30 || id==29) testDeck[6]=id;
        GameManager g(testDeck,testDeck);
        g.seed(111); g.reset(); configureTowers(g);
        if (!g.setHand(t,{id,6,40,24})) throw runtime_error("bad fixture");
        g.setElixir(t,10);
        float py = id==33 ? 16.f : id==15 ? 15.f : 27.f;
        deploy(g,t,id,3,localY(t,py));
        for(int i=0;i<150;++i) g.step();
        cout<<t<<' '<<id<<' '<<3584-g.getTowerHp(1-t,1)<<' '<<3584-g.getTowerHp(1-t,2)<<'\n';
    }
}

struct Agent {
    Policy weights;
    int style;  // 0: trainable Hog, 1+: rules for a different deck.
    int preference;
    int lastPush = -1000, lastPlay = -1000;
    array<int, 8> counts{};
    int played = 0;
    double spent = 0;

    Action choose(const GameManager& g, int t, int tick) const {
        double e = g.getElixir(t);
        Action best;
        if (e < 1.0 || tick-lastPlay < 10) return best;
        Lane side[2];
        for (int k=0; k<2; ++k) {
            side[k].hp = max(0, g.getTowerHp(1-t,k+1));
            side[k].ours = max(0, g.getTowerHp(t,k+1));
        }
        for (auto& u : g.getBoard().getEntities()) {
            if (!u->isAlive() || u->isTower() || !u->isTargetable()) continue;
            auto& a = side[u->position.x >= ArenaLayout::CENTER_X];
            float y = localY(t, u->position.y);
            double value = min(1.8, u->hp/950.0 + 0.16);
            if (u->team == t) {
                if (u->isBuilding()) a.ownTowerDefense = true;
                else if (y >= 7 && y < 26) a.friends += value;
            } else if (u->isBuilding()) {
                a.nearestBuilding = min(a.nearestBuilding, y);
            } else if (y <= 22) {
                if (y < a.nearY) { a.nearY = y; a.nearX = u->position.x; }
                value *= y <= 16.5 ? 1.0 : 0.42;
                a.enemy += value;
                if (u->isFlying) a.air += value;
                if (u->hp > 1150 || u->cardId==15 || u->cardId==82) a.tank += value;
                if (!u->isFlying && y < 20) ++a.swarm;
            }
        }
        auto& w = weights;
        auto& hand = g.getHand(t);
        bool hogReady = find(hand.begin(),hand.end(),15) != hand.end();
        bool doubles = tick >= GameManager::DOUBLE_ELIXIR_TICK;
        double danger = min(2., side[0].enemy+side[1].enemy);
        const auto& state = t ? g.playerOpponent : g.playerAI;
        for (size_t slot=0;slot<hand.size();++slot) {
            if (state.handCooldownTicks[slot]>0) continue;
            int id=hand[slot];
            auto& def = info(id);
            if (e < def.cost) continue;
            for (int k=0; k<2; ++k) {
                auto& a = side[k]; auto& b = side[1-k];
                float x = k ? 14.f : 3.f, center = k ? 10.f : 7.f, dx = k ? -1.f : 1.f;
                double risk = min(a.enemy, 2.);
                double need = max(0., risk - 0.28*a.friends - (a.ownTowerDefense ? 0.65 : 0.0));
                double support = min(1.5, a.friends);
                double weak = a.hp && b.hp ? clamp((b.hp-a.hp)/1000., -1.,1.) : (a.hp ? .9 : -.9);
                double lane = .12*(k==preference) + (.8+.28*w[40])*weak;
                if (!a.hp) lane -= 2.5;
                double push = lane + (.70+.25*w[41])*support - (.65+.32*w[42])*risk
                            - (.85+.35*w[43])*(min(a.nearestBuilding,b.nearestBuilding)<24);
                double bank = e-6.;
                double reserve = max(0., 2.95-(e-def.cost));
                double base = .52*bank + 2.4*(e>=9.75) - (.48+.22*w[44])*reserve;
                double priority = 0;
                float px=x, py=15;
                float front = clamp(a.nearY-2, 4.f, 14.f);
                if (!style) {
                    int j = int(find(decks[0].begin(),decks[0].end(),id)-decks[0].begin());
                    if (j >= 8) throw runtime_error("unexpected Hog card");
                    priority = .75*w[5*j] + .62*w[5*j+1]*risk + .21*w[5*j+2]*bank
                             + .50*w[5*j+3]*support + .55*w[5*j+4]*doubles;
                    switch(id) {
                    case 15:
                        priority += 1.20 + base + push - (.68+.32*w[45])*min(b.enemy,1.8)
                                  + .4*doubles;
                        px = x + dx * float(clamp(round(w[46]), -1., 1.));
                        break;
                    case 6:
                        priority += -.9+.41*bank+2.45*need+min(a.air,1.5)*2.4-.30*support;
                        px = x + dx * float(clamp(2.+round(w[47]),0.,4.));
                        py = float(clamp((risk>.15 ? 8. : 3.)+round(w[48]),2.,12.));
                        break;
                    case 40:
                        priority += -.55+.49*bank+.30*lane+.85*need + (hogReady && e>=6 ? 1.2 : 0.);
                        if (risk>.4) { px=center; py=11; }
                        break;
                    case 25:
                        priority += -2.45 + .22*bank + 2.5*need + 1.65*min(a.tank,1.)
                                  - 3.3*a.ownTowerDefense - 2.*min(a.air,1.);
                        px = center + dx*float(clamp(round(w[49]),-2.,1.));
                        py = float(clamp(11.+round(w[50]),8.,14.));
                        break;
                    case 24:
                        priority += -.63+.36*bank+1.30*need - min(1.,a.air) - .3*support
                                  + (!hogReady ? .48 : 0.);
                        px = risk>.25 ? center : x;
                        py = risk>.25 ? front : 4;
                        break;
                    case 72:
                        priority += -.45+.34*bank+1.22*need + .33*lane + .46*support
                                  + .54*(tick-lastPush<=25);
                        py = risk>.25 ? front : 15;
                        break;
                    case 7:
                        priority += -1.10+.42*bank+.72*lane+.75*(tick>=1800)
                                  + 6.*(a.hp>0 && a.hp<=207) + 1.65*(a.nearestBuilding<26);
                        py=27;
                        if ((risk>1.15 || a.swarm>=3) && a.hp>207) {
                            priority += (1.10+.36*w[51])*risk;
                            px=a.nearX; py=max(1.f,a.nearY-1.f);
                        } else if (a.nearestBuilding<25 && a.hp>207) {
                            px=center; py=a.nearestBuilding;
                        }
                        break;
                    case 33:
                        priority += -1.03+.36*bank + .2*lane + 1.03*min(a.swarm,4)
                                  + .45*need+.35*(tick-lastPush<30)+.45*doubles;
                        py = a.swarm ? max(1.f,min(16.f,a.nearY-2)) : 16;
                        break;
                    }
                    if (id==15 || id==7) priority += .48*w[52]*(a.hp>0 && a.hp<800);
                    if (id!=15 && id!=7) priority += .38*w[53]*(a.ours>0 && a.ours<800)*risk;
                    priority += .35*w[54]*danger + .50*w[55]*(tick-lastPlay<25);
                } else {
                    // Fixed out-of-deck policies share no trainable parameters.
                    if (def.isBuilding) {
                        priority = -2.1 + 2.6*need + min(1.,a.tank) - 2.7*a.ownTowerDefense;
                        px=center; py=11;
                    } else if (id==109) {
                        priority=1.0+base+push; py=27;
                    } else if (id==33 || id==101) {
                        priority=-1+.36*bank+1.1*min(a.swarm,4)+.3*lane;
                        py=a.swarm? front : (id==33?16:15);
                    } else if (def.isSpell) {
                        priority=-1.6+.37*bank+.9*lane+2.*(a.swarm>=3)+min(1.,a.air)
                                 +5*(a.hp && a.hp<=def.cost*45);
                        py=27;
                        if (a.swarm>=3 || a.air>.7) {px=a.nearX; py=max(1.f,a.nearY-1.f);}
                    } else if (id==82 || id==15 || id==2 || id==18) {
                        priority=1.3+base+push-.5*min(b.enemy,1.5);
                    } else {
                        priority=-.65+.47*bank+.45*lane+1.8*need+.4*support;
                        if (id==77) {px=center; py=11; priority+=.7;}
                        else if (risk>.2) py=(id==6 || id==67 || id==71) ? 9.f : front;
                        else if (id==13 || id==71) py=4;
                    }
                }
                if (priority>best.score && legal(g,t,id,px,localY(t,py)))
                    best={id,px,localY(t,py),priority};
            }
        }
        return best;
    }
    void commit(GameManager& g, int t, int tick, Action a, bool trace) {
        if (a.card<0) return;
        float before=g.getElixir(t);
        deploy(g,t,a.card,a.x,a.y);
        lastPlay=tick;
        if (a.card==15) lastPush=tick;
        ++played;
        spent+=before-g.getElixir(t);
        if (!style) ++counts.at(find(decks[0].begin(),decks[0].end(),a.card)-decks[0].begin());
        if (trace) cout<<"@ "<<tick<<' '<<t<<' '<<a.card<<' '<<a.x<<' '<<a.y<<' '<<before<<' '
                       <<g.getTowerHp(t,1)<<' '<<g.getTowerHp(t,2)<<'\n';
    }
};

void battle(unsigned seed, int seat, int opponent, const Policy& candidate, const Policy& rival, bool trace) {
    int d[2]={seat ? opponent : 0, seat ? 0 : opponent};
    GameManager g(decks.at(d[0]), decks.at(d[1]), TowerTroopType::TowerPrincess, TowerTroopType::TowerPrincess);
    g.seed(seed); g.reset(); configureTowers(g);
    Agent players[2]{{seat ? rival : candidate, d[0], int((seed>>2)&1)},
                     {seat ? candidate : rival, d[1], int((seed>>5)&1)}};
    for (int tick=0;tick<END_TICK && !g.isGameOver();++tick) {
        if (tick%INTERVAL==0) {
            // Both decide on the exact same pre-play state.
            auto a=players[0].choose(g,0,tick), b=players[1].choose(g,1,tick);
            players[0].commit(g,0,tick,a,trace);
            players[1].commit(g,1,tick,b,trace);
        }
        g.step();
    }
    int loser=g.isGameOver()? g.getLoserTeam() : TimeoutRules::resolve(g.getBoard()).loserTeam;
    auto c=MatchRules::census(g.getBoard());
    cout<<(loser==-1?0:(loser==seat?-1:1))<<' '<<g.getCurrentTick();
    for (int t : {seat,1-seat}) {
        cout<<' '<<c.alive[t]<<' '<<players[t].played<<' '<<int(round(players[t].spent));
        for (int i=0;i<3;++i) cout<<' '<<max(0,g.getTowerHp(t,i));
    }
    for(int n:players[seat].counts) cout<<' '<<n;
    cout<<'\n';
}

int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);
    try {
        int n,seat,opponent,trace;
        unsigned seed;
        while (cin>>n) {
            if (n==-2) { checkScenario(); cout<<flush; continue; }
            if (n==-1) {
                for (int id:decks[0]) cout<<id<<' '<<info(id).cost<<' '<<info(id).name<<'\n';
                cout<<flush;
                continue;
            }
            if (n<1 || n>2048) throw runtime_error("bad batch size");
            Policy a{},b{};
            for (double& v:a) if (!(cin>>v) || !isfinite(v)) throw runtime_error("bad policy");
            for (double& v:b) if (!(cin>>v) || !isfinite(v)) throw runtime_error("bad opponent");
            for (int i=0;i<n;++i) {
                if (!(cin>>seed>>seat>>opponent>>trace) || (seat!=0 && seat!=1)) throw runtime_error("bad task");
                battle(seed,seat,opponent,a,b,trace!=0);
            }
            cout<<flush;
        }
    } catch (const exception& e) {
        cerr<<e.what()<<endl;
        return 1;
    }
}
