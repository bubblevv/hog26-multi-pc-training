// Independent measurements on the pinned simulation, without either policy.
#include "GameManager.h"
#include <iostream>

struct AirTarget : Entity {
    AirTarget(int id, float y, int team) : Entity(id, 8, y, 2000, team) { isFlying = true; }
    void update(Board&) override {}
};

int main() {
    auto& registry = CardRegistry::getInstance();
    for (int id: {13, 148, 36, 157, 53, 116, 117, 120, 87}) {
        Board board;
        auto def=registry.getCard(id);
        if (def->isEvolution) def->spawnEvolvedEntity(8, 12, 0, board);
        else def->spawnEntity(8, 12, 0, board);
        for (size_t i=0; i < board.pendingEntityCount(); i++) {
            auto unit=std::dynamic_pointer_cast<CombatEntity>(board.getPendingEntity(i));
            if (unit) std::cout << "unit " << id << ' ' << unit->hp << ' ' << unit->getBaseDamage()
                                << ' ' << unit->getAttackCooldown() << '\n';
        }
    }
    // Three successive deployments, both perspectives. A cannon cannot shoot air.
    std::vector<int> deck{129,175,125,15,6,72,7,33};
    GameManager test(deck,deck);
    test.seed(4); test.reset();
    std::cout << "rules " << test.getElixir(0) << ' ' << test.getElixir(1)
              << ' ' << GameManager::elixirMultiplierAtTick(2399)
              << ' ' << GameManager::elixirMultiplierAtTick(2400)
              << ' ' << registry.getCard(104)->cost << ' ' << registry.getCard(119)->cost << '\n';
    for (int n: {1,2,4,5}) {
        Board b;
        auto target=std::make_shared<AirTarget>(b.allocateId(),12.f,1);
        b.addEntity(target);
        for (int i=1;i<n;i++) b.addEntity(std::make_shared<AirTarget>(b.allocateId(),12.f,1));
        registry.getCard(104)->spawnEntity(8,12,0,b);
        b.commitPendingEntities(0);
        for (int i=0;i<30;i++) for (auto& u:b.getEntities())
            if (u->isAlive() && u->team==0) u->update(b);
        std::cout << "void " << n << ' ' << 2000-target->hp << '\n';
    }
    for (int t: {0,1}) {
        GameManager g(deck,deck);
        g.seed(10); g.reset();
        float y=t ? 21.f : 12.f;
        Board& b=g.getBoard();
        auto target=std::make_shared<AirTarget>(b.allocateId(),y,1-t);
        b.addEntity(target);
        for (int i=1;i<=3;i++) {
            g.setElixir(t,10);
            if (!g.setHand(t,{129,175,15,6}) || !g.playCard(t,129,8,y)) return 2;
            b.commitPendingEntities(0);
            for (int n=1;n<=9;n++) {
                // Isolate the burst from princess tower fire.
                for (auto& u:b.getEntities())
                    if (u->isAlive() && u->team==t && u->cardId==25 && dynamic_cast<AreaSpell*>(u.get()))
                        u->update(b);
                std::cout << "cannon " << t << ' ' << i << ' ' << n << ' ' << 2000-target->hp << '\n';
            }
            for (auto& u:b.getEntities()) if (u->team==t && u->cardId==25) u->hp=0;
        }
    }
}
