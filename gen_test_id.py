# -*- coding: utf-8 -*-
"""测试数据生成器：姓名 / 身份证 / 手机号，结果写入 CSV。

用法示例：
    python gen_test_id.py                          # 交互式输入
    python gen_test_id.py -r 610115 -d 19920615 -n 20 -f -o out.csv
"""
import argparse
import csv
import os
import random
import re
import sys
import time
from dataclasses import dataclass, field

SURNAMES = list("赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏陶姜"
                "戚谢邹喻柏水窦章云苏潘葛奚范彭郎鲁韦昌马苗凤花方俞任袁柳酆鲍史唐"
                "费廉岑薛雷贺倪汤滕殷罗毕郝邬安常乐于时傅皮卞齐康伍余元卜顾孟平黄"
                "和穆萧尹姚邵湛汪祁毛禹狄米贝明臧计伏成戴谈宋茅庞熊纪舒屈项祝董梁"
                "杜阮蓝闵席季麻强贾路娄危江童颜郭梅盛林刁钟徐邱骆高夏蔡田樊胡凌霍"
                "虞万支柯昝管卢莫经房裘缪干解应宗丁宣贲邓郁单杭洪包诸左石崔吉钮龚"
                "程嵇邢滑裴陆荣翁荀羊於惠甄曲家封芮羿储靳汲邴糜松井段富巫乌焦巴弓"
                "牧隗山谷车侯宓蓬全郗班仰秋仲伊宫宁仇栾暴甘斜厉戎祖武符刘景詹束龙"
                "叶幸司韶郜黎蓟薄印宿白怀蒲台从鄂索咸籍赖卓蔺屠蒙池乔阴郁胥能苍双")

GIVEN_CHARS = list("伟刚勇毅俊峰强军平保东文辉力明永健世广志义兴良海山仁波宁贵福生"
                   "龙元全国胜学祥才发武新利清飞彬富顺信子杰涛昌成康星光天达安岩中"
                   "茂进林有坚和彪博诚先敬震振壮会思群豪心邦承乐绍功松善厚庆磊民友"
                   "裕河哲江超浩亮政谦亨奇固之轮翰朗伯宏言若鸣朋斌梁栋维启克伦翔旭"
                   "鹏泽晨辰士以建家致树炎德行时泰盛雄琛钧冠策腾楠榕风航弘"
                   "秀娟英华慧巧美娜静淑惠珠翠雅芝玉萍红娥玲芬芳燕彩春菊兰凤洁梅琳"
                   "素云莲真环雪荣爱妹霞香月莺媛艳瑞凡佳嘉琼勤珍贞莉桂娣叶璧璐娅琦"
                   "晶妍茜秋珊莎锦黛青倩婷姣婉娴瑾颖露瑶怡婵雁蓓纨仪荷丹蓉眉君琴蕊"
                   "薇菁梦岚苑婕馨瑗琰韵融园艺咏卿聪澜纯毓悦昭冰爽琬茗羽希欣飘育滢"
                   "馥筠柔竹霭凝晓欢霄枫芸菲寒伊亚宜可姬舒影荔枝思丽")

PHONE_PREFIXES = ["130", "131", "132", "133", "134", "135", "136", "137", "138", "139",
                  "145", "147", "149",
                  "150", "151", "152", "153", "155", "156", "157", "158", "159",
                  "166", "170", "171", "172", "173", "175", "176", "177", "178", "180",
                  "181", "182", "183", "184", "185", "186", "187", "188", "189", "191",
                  "198", "199"]

CHECK_MAP = list("10X98765432")
WEIGHTS = [7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2]
DIGITS = "0123456789"


@dataclass
class Record:
    name: str
    id_no: str
    phone: str
    gender: str  # 男 / 女


def gen_name() -> str:
    surname = random.choice(SURNAMES)
    given = "".join(random.choice(GIVEN_CHARS) for _ in range(random.choice((1, 2, 2))))
    return surname + given


def gen_id(region_code: str, birthdate: str, female: bool) -> str:
    seq = random.randint(1 if female else 2, 998)
    if seq % 2 == (0 if female else 1):
        seq -= 1
    body = f"{region_code}{birthdate}{seq:03d}"
    total = sum(int(c) * w for c, w in zip(body, WEIGHTS))
    return body + CHECK_MAP[total % 11]


def gen_phone() -> str:
    return random.choice(PHONE_PREFIXES) + "".join(random.choice(DIGITS) for _ in range(8))


def gen_records(region_code: str, birthdate: str, count: int, gender: str) -> list:
    records: list = []
    names = set()
    ids = set()
    phones = set()
    while len(records) < count:
        female = random.choice((True, False)) if gender == "" else (gender == "f")
        name = gen_name()
        if name in names:
            continue
        id_no = gen_id(region_code, birthdate, female)
        if id_no in ids:
            continue
        phone = gen_phone()
        if phone in phones:
            continue
        names.add(name)
        ids.add(id_no)
        phones.add(phone)
        records.append(Record(name, id_no, phone, "女" if female else "男"))
    return records


def write_csv(path: str, records: list) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["姓名", "身份证号", "手机号", "性别"])
        writer.writerows((r.name, r.id_no, r.phone, r.gender) for r in records)


def _ask(prompt: str, regex: str, hint: str, default: str = "") -> str:
    while True:
        val = input(prompt).strip() or default
        if re.fullmatch(regex, val):
            return val
        print(f"格式无效（应形如 {hint}），请重新输入。")


def parse_args():
    p = argparse.ArgumentParser(description="生成测试用姓名/身份证/手机号并写入 CSV")
    p.add_argument("-r", "--region", help="6 位行政区划代码，如 610115")
    p.add_argument("-d", "--birthdate", help="出生日期 YYYYMMDD，如 19920615")
    p.add_argument("-n", "--count", type=int, default=10, help="生成数量，默认 10")
    p.add_argument("-g", "--gender", choices=("m", "f"), help="固定性别")
    p.add_argument("-o", "--output", help="输出 CSV 路径")
    return p.parse_args()


def main() -> None:
    args = parse_args()

    region = args.region
    if not region:
        region = _ask("请输入6位行政区划代码（如 610115 西安临潼）：", r"\d{6}", "610115")
    elif not re.fullmatch(r"\d{6}", region):
        sys.exit(f"无效区划代码: {region}")

    birth = args.birthdate
    if not birth:
        birth = _ask("请输入出生日期 YYYYMMDD（如 19920615）：",
                     r"(19\d{2}|20[0-2]\d)(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])",
                     "19920615")
    elif not re.fullmatch(r"(19\d{2}|20[0-2]\d)(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])", birth):
        sys.exit(f"无效出生日期: {birth}")

    gender = args.gender or ""

    out = args.output or f"test_id_{time.strftime('%Y%m%d_%H%M%S')}.csv"
    if not os.path.splitext(out)[1]:
        out += ".csv"

    records = gen_records(region, birth, args.count, gender)
    write_csv(out, records)

    print(f"\n已生成 {len(records)} 条记录，写入: {os.path.abspath(out)}")
    print(f"{'姓名':<6}{'身份证号':<20}{'手机号':<14}{'性别'}")
    for r in records:
        print(f"{r.name:<6}{r.id_no:<20}{r.phone:<14}{r.gender}")


if __name__ == "__main__":
    main()