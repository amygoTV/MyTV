# -*- coding: utf-8 -*-
"""用影视仓（FongMi TV）的真实反序列化规则校验 红果短剧.py 的 homeContent 输出。

影视仓的关键解析链（源码见 FongMi/TV @ fongmi 分支）：
  SiteApi.homeContent(site)
    -> spider.homeContent(true)   // python 侧 app.py: encode_json(ru.homeContent(filter))
    -> Result.fromJson(home)       // Gson 解析 "class" -> types, "list" -> list, "filters" -> filters
    -> setTypes(site, result)       // 按站点 categories 过滤 types
  TypeAdapter.setItems(result)
    mItems.addAll(result.getTypes());
    if (!result.getList().isEmpty()) mItems.add(0, home());   // 首页固定加一个「推荐」

影视仓 Result bean（关键字段）：
  @SerializedName("class")   List<Class> types;   // Class: type_id / type_name
  @SerializedName("list")    List<Vod>   list;
  @SerializedName("filters") LinkedHashMap<String, List<Filter>> filters;  // 走 FilterAdapter

FilterAdapter 要求：filters 每个 value 必须是 JsonArray（否则走 getAsJsonArray() 抛异常），
每个元素反序列化成 Filter：{key, name, value:[{n,v}]}。

本脚本按上述规则做等价校验，找出影视仓侧会丢失/报错的地方。
"""

import importlib.util
import json
import sys
import types


def load_spider():
    mod = types.ModuleType("base")
    sub = types.ModuleType("base.spider")

    class Spider:
        def __init__(self):
            pass

    sub.Spider = Spider
    mod.spider = sub
    sys.modules["base"] = mod
    sys.modules["base.spider"] = sub
    spec = importlib.util.spec_from_file_location("hg", "xiaosa/api/红果短剧.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def check_filters(filters, problems):
    """等价于影视仓 FilterAdapter.deserialize 的校验。"""
    if not isinstance(filters, dict):
        problems.append("filters 不是对象: %r" % type(filters))
        return
    for key, value in filters.items():
        if not isinstance(key, str):
            problems.append("filters key 非字符串: %r" % key)
        if isinstance(value, dict):
            items = [value]
        elif isinstance(value, list):
            items = value
        else:
            problems.append("filters[%s] 既不是对象也不是数组: %r" % (key, type(value)))
            continue
        for it in items:
            if not isinstance(it, dict):
                problems.append("filters[%s] 元素不是对象: %r" % (key, type(it)))
                continue
            if "key" not in it or "name" not in it:
                problems.append("filters[%s] 元素缺 key/name: %r" % (key, it))
            v = it.get("value")
            if v is not None:
                if not isinstance(v, list):
                    problems.append("filters[%s].value 不是数组: %r" % (key, type(v)))
                else:
                    for vv in v:
                        if not isinstance(vv, dict) or "n" not in vv or "v" not in vv:
                            problems.append("filters[%s].value 元素格式错: %r" % (key, vv))


def main():
    m = load_spider()
    s = m.Spider()
    s.init("")
    home = s.homeContent(True)

    problems = []

    # 1) 影视仓 app.py: encode_json -> json.dumps(..., ensure_ascii=False, separators=(",",":"), allow_nan=False)
    try:
        text = json.dumps(home, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    except Exception as e:
        print("FAIL encode_json: %s: %s" % (type(e).__name__, e))
        return 1

    # 2) Result.fromJson -> Gson
    data = json.loads(text)

    types_ = data.get("class")
    if not isinstance(types_, list) or not types_:
        problems.append("class 缺失或为空 -> 影视仓 getTypes() 为空 -> 首页无分类")
    else:
        for c in types_:
            if not isinstance(c, dict):
                problems.append("class 元素不是对象: %r" % type(c))
                continue
            if not c.get("type_id"):
                problems.append("class 元素缺 type_id: %r" % c)
            if not c.get("type_name"):
                problems.append("class 元素缺 type_name: %r" % c)

    vods = data.get("list")
    if not isinstance(vods, list):
        problems.append("list 不是数组")

    check_filters(data.get("filters"), problems)

    print("homeContent -> class=%d list=%d filters=%d" % (
        len(types_ or []), len(vods or []), len(data.get("filters") or {})))
    print("class:", json.dumps(types_, ensure_ascii=False))
    print("filters keys:", list((data.get("filters") or {}).keys()))

    if problems:
        print("\nPROBLEMS (%d):" % len(problems))
        for p in problems:
            print("  -", p)
        return 1
    print("\nOK: 影视仓解析规则全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
