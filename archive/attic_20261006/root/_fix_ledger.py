import json

d = json.load(open("signal_ledger.json"))
for r in d["signals"]:
    if "MAINLINE_AI" in r.get("id", ""):
        print("FOUND", r["id"])
        r["note"] = (
            "美股8/13数据已更正: 光通信回撤(Lumentum -5.58%/Coherent -7.99%)非爆发; "
            "存储爆发(闪迪+13.7%/美光+4.2%/海力士+7.3%); SMCI+4.1%. "
            "主线分化: 存储/服务器PCB顺风, 光通信逆风. 权重63%仍该信板块主线, 但须分链判断顺逆风"
        )
        r["signal"] = (
            "板块主线分化(存储+AI服务器PCB顺风/光通信逆风): 权重63%该信主线, "
            "但光通信逆风期持有不追不补"
        )
json.dump(d, open("signal_ledger.json", "w"), ensure_ascii=False, indent=2)
print("ledger updated")
