"""Generate the acceptance index from the paired exam and saved PC matches."""
from collections import Counter
from pathlib import Path

from tools.hog_lab import matches
from . import data, offline_guide_exam as exam, offline_lessons as lessons
from .offline_review import check

OUT = lessons.OUT
CARDS = ('猪','火枪','冰人','炮','骷髅','冰灵','火球','滚木')
MODES = {'guard':'守塔','trade':'反打','attack':'进攻','activate':'开王',
         'push':'同路绕活炮','finish':'收塔'}
NAMES = {'horde':'亡灵大军过桥','outer-ice':'敌方冰人先行，野猪走外侧',
         'combo':'敌方冰人先行，野猪走中路','kite-loon':'气球残血，锁定晚补防',
         'log-push':'骷髅海拦猪后补法术','push-deep':'炮位 (7,22)',
         'push-high':'炮位 (7,20)','push-mid':'炮位 (8,21)'}


def link(title, row, collection):
    url = (f"http://127.0.0.1:8773/matches?collection=pc-{collection}&id={row['id']}"
           f"&route={row['route']}&seat=1&tick={row['tick']}&play=0")
    return f'[{title}]({url})'


def index():
    report = data.read(exam.OUT/'verified.json',exam.stamp())
    saved = {v['key']:v for v in data.read(OUT/'matches.json') if v['tag'].startswith('guide')}
    points = Counter()
    table = []
    for i,side,j,c,r in exam.records():
        passed = lessons.success(c.mode,r['pair'],r['control'])
        points[c.key] += int(passed)
        row = saved[c.key]
        if row['id']!=f"pc-{row['tag']}-{r['wave'][0]}":
            continue
        record = matches.read(row['id'])
        routes = {route['id']:route for route in record['routes']}
        route = routes[row['route']]
        check(route['pair']==row['scores'][row['route']] and
              [v[:2] for v in route['pair']]==[[v['loss'],v['gain']] for v in r['pair']],
              '存档结算与题库不一致')
        check(len(route['moves'])==len(r['prior'])+len(r['plan']),'回放出牌数量有误')
        score = report['scores'][c.key]
        result = f"{score['passed']}/{score['groups']}"
        title = NAMES.get(c.key,row['title'].split(' · ',2)[2])
        seq = ' → '.join(CARDS[m[1]] for m in r['plan']) or '不补牌'
        table.append(f"| {i+1:02} | {link(title,row,'guide')} | {MODES[c.mode]} | {seq} | {result} |")
    check(len(saved)==len(table)==len(points)==68 and
          all(s['passed']==points[k] for k,s in report['scores'].items()),'遗漏题目')
    check(report['total']['passed']==sum(points.values()) and report['complete']==62,
          '总分与逐题结果不一致')
    return table


def write():
    table = index()
    head = """# 2.6 速猪攻略验收

每个题名都直达本机对局。点「换边」检查另一席，切换路线比较同一起手。表内按实战回执列出示范局从决策点开始的出牌，题设已经打出的牌不重复列。左右路统一按己方在下方的零基坐标表示，20 刻为一秒。

**[原题回执](exam/verified.json)**　68 题各 8 副新牌序，每副左右路各换边，要求两席同时满足条件。第二轮 952/1,088 组，本轮 992/1,088 组，整题通过数从 59 提高到 62。换牌序仍保留题设所需的起手牌。己方仅使用固定八张牌。训练的是电脑局面选招，整局模型未更换。

- 守塔要求总塔损为零。开王要求国王塔受伤且存活，两座公主塔完好。
- 进攻和反打要求己方零损，且两席打塔伤害均高于不补牌。第 40 题包含法术伤害，另测野猪首锤。
- 同路绕活炮要求野猪对指定塔造成一锤，命中后加农炮仍在。收塔要求对照未拆、补牌后拆掉目标塔，己方零损。

## 六道未过的原题

| 题号 | 原条件下的结果 | 调整打法后的独立测试 |
| --- | --- | --- |
| 12、57 | 钻机出土也计塔损，两席未能同时零损 | [钻机再接桶](dig/verified_events/relay/timing/verified.json)两批 1,728 和 864 组均没有出土后的追加伤害 |
| 43 | 首张火枪手已下，第 134 刻才补牌，仍受气球死亡伤害 | [提前补防](cover/verified.json)三种时机 720/720 |
| 45、46、47 | 野猪没有在炮存活时敲到同路塔 | [按塔血选路](lanes/verified.json)满血换路 48/48，残塔拆炮再收塔 96/96 |

## 对照验收

- [第 40 题的延伸](escort/exam/guard/paired/angles/legal/check/late/depth/test/verified.json)　先按手牌与费用选是否提前滚木，看到守军后才决定补火球。第 69 刻骷髅海的回归题保留在第三批。五批接桶 11,664 组双席零损。单测拦猪时，720 组均有双席野猪命中。同步比较先前猪位，总用费多 1,984。两项分开计，不能把接桶时其他兵的伤害折成野猪命中。
- [第 28、58 题的延伸](ice-hog/support/test/verified.json)　对手先出冰人，野猪出现 25 刻后单炮拉中。两题的 32 组原牌序各省 1 费。另测 576 组单炮、576 组无炮，均双席零损。无炮起手用火枪手、骷髅兵、冰灵共 6 费。[再接飞桶](ice-hog/support/test/relay/verified.json)直接沿用旧接法时，单炮 945/1,728，原先骷髅兵加炮 1,268/1,728。
- [护枪后接反攻](cover/budget/relay/draw/test/verified.json)　原题和新时机各 4,320 组守住且打塔。每批较上轮多花 1,848 费。
- [残血塔和骑士](finish/knight/verified.json)　36、248、304、423 血分别选择滚木、火球、双法术、野猪，32/32。按本地双方 16 级结算。

## 逐题回放

| 题号 | 对局 | 验收条件 | 示范局实际补牌 | 通过组数 |
| --- | --- | --- | --- | --- |
"""
    path = OUT/'README.md'
    path.write_text(head+'\n'.join(table)+'\n',encoding='utf-8')
    print(len(table),'verified guide rows',path)


if __name__=='__main__':
    write()
