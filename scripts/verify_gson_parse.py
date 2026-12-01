#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""精确复刻影视仓（FongMi/TV）Java 端的 Gson 反序列化，验证 py 脚本产出的
home / homeVideo JSON 能否被 Result 成功解析。

为什么需要这个
--------------
影视仓 SiteApi.homeContent() 里：
    result = Result.fromJson(home);          // ← 赋值在两个 spider 调用之后
    List<Vod> list = Result.fromJson(video).getList();
而 Result.objectFrom() 是：
    try { return App.gson().fromJson(str, Result.class); }
    catch (Exception e) { return empty(); }   // ← 任何解析异常都变成「空结果」
所以只要 Gson 解析抛异常（字段类型不符 / filters 结构不对 / NaN 等），
站点就会表现为「推荐为空 + 无分类」—— 与用户的现象完全一致。

之前所有验证都只测了 Python 端能否产出 JSON，从未验证 Java 端能否解析。
本脚本按 Result / Class / Vod / Filter / Value 的真实字段定义与类型，
复刻 Gson 的行为（含 FilterAdapter.getAsJsonArray() 的强转），做端到端校验。
"""
import io
import json
import math
import sys
import types

# ---------------------------------------------------------------- 复刻 Java 侧

class JavaFail(Exception):
    """模拟 Gson 抛出的解析异常。"""


def gson_get_string(obj, key, default=None):
    if not isinstance(obj, dict):
        raise JavaFail("expected object for '%s'" % key)
    v = obj.get(key, default)
    if v is None:
        return default
    if not isinstance(v, str):
        raise JavaFail("expected String for '%s' but got %s" % (key, type(v).__name__))
    return v


def gson_get_bool(obj, key, default=False):
    if not isinstance(obj, dict):
        raise JavaFail("expected object")
    v = obj.get(key, default)
    if v is None:
        return default
    if not isinstance(v, bool):
        raise JavaFail("expected boolean for '%s'" % key)
    return v


def gson_get_list(obj, key):
    """List<T> 字段：null -> null（bean 里保持 null），否则必须是数组。"""
    if not isinstance(obj, dict):
        raise JavaFail("expected object")
    if key not in obj or obj[key] is None:
        return None
    v = obj[key]
    if not isinstance(v, list):
        raise JavaFail("expected array for '%s' but got %s" % (key, type(v).__name__))
    return v


def parse_class(item):
    """Class bean: type_id/name alternate, type_flag, filters, land, circle, ratio"""
    if not isinstance(item, dict):
        raise JavaFail("class item not object")
    tid = item.get("type_id", item.get("id"))
    tname = item.get("type_name", item.get("name"))
    if tid is not None and not isinstance(tid, str):
        raise JavaFail("Class.type_id must be String")
    if tname is not None and not isinstance(tname, str):
        raise JavaFail("Class.type_name must be String")
    for k in ("type_flag", "land", "circle", "ratio"):
        if k in item and item[k] is not None and not isinstance(item[k], str):
            raise JavaFail("Class.%s must be String" % k)
    if "filters" in item and item["filters"] is not None:
        if not isinstance(item["filters"], list):
            raise JavaFail("Class.filters must be array")
        parse_filter_array(item["filters"])
    return {"type_id": tid, "type_name": tname}


def parse_value(item):
    """Value bean: n / v 都是 String"""
    if not isinstance(item, dict):
        raise JavaFail("Value item not object")
    n = gson_get_string(item, "n", "")
    v = gson_get_string(item, "v", "")
    return {"n": n, "v": v}


def parse_filter(item):
    """Filter bean: key/name/init String, value List<Value>"""
    if not isinstance(item, dict):
        raise JavaFail("Filter item not object")
    key = gson_get_string(item, "key", "")
    name = gson_get_string(item, "name", "")
    init = gson_get_string(item, "init", "")
    values = []
    raw = item.get("value")
    if raw is not None:
        if not isinstance(raw, list):
            raise JavaFail("Filter.value must be array")
        for v in raw:
            values.append(parse_value(v))
    # Filter.check(): Iterables.removeIf(getValue(), isNull) —— 不会抛
    return {"key": key, "name": name, "init": init, "value": values}


def parse_filter_array(arr):
    for f in arr:
        parse_filter(f)
    return True


def parse_filters(raw):
    """FilterAdapter: LinkedHashMap<String, List<Filter>>

    关键：value 若是 JsonObject -> 单个 Filter；
          否则 element.getAsJsonArray() —— 非数组会抛 IllegalStateException！
    """
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise JavaFail("filters must be object")
    out = {}
    for key, element in raw.items():
        if isinstance(element, dict):
            out[key] = [parse_filter(element)]
        elif isinstance(element, list):
            out[key] = [parse_filter(x) for x in element]
        else:
            # JsonElement.getAsJsonArray() 对 primitive 抛 IllegalStateException
            raise JavaFail("filters['%s'] is neither object nor array (getAsJsonArray would throw)" % key)
    return out


def parse_vod(item):
    """Vod bean: 一堆 String 字段 + action 等"""
    if not isinstance(item, dict):
        raise JavaFail("Vod item not object")
    for k in ("vod_id", "vod_name", "type_name", "vod_pic", "vod_remarks", "vod_year",
              "vod_area", "vod_director", "vod_actor", "vod_content", "vod_play_from",
              "vod_play_url", "vod_play_id", "vod_tag"):
        if k in item and item[k] is not None and not isinstance(item[k], str):
            raise JavaFail("Vod.%s must be String but got %s (value=%r)" % (k, type(item[k]).__name__, item[k]))
    if "action" in item and item["action"] is not None and not isinstance(item["action"], (str, dict)):
        raise JavaFail("Vod.action must be String or object")
    return {k: v for k, v in item.items() if k != "action"}


def parse_result(raw_text):
    """复刻 Result.objectFrom + Result.fromJson

    返回 (ok, result_dict_or_None, err)
    """
    try:
        obj = json.loads(raw_text)
    except Exception as e:
        return False, None, "JSON syntax error: %s" % e
    if not isinstance(obj, dict):
        return False, None, "root must be object"
    try:
        result = {}
        types_ = gson_get_list(obj, "class")
        result["types"] = [parse_class(x) for x in types_] if types_ is not None else None
        lst = gson_get_list(obj, "list")
        result["list"] = [parse_vod(x) for x in lst] if lst is not None else None
        result["filters"] = parse_filters(obj.get("filters"))
        for k in ("msg", "web", "flag", "desc", "format", "click", "key", "artwork", "jxFrom"):
            if k in obj and obj[k] is not None:
                if k == "msg":
                    result[k] = gson_get_string(obj, k, "")
                elif k == "web":
                    if not isinstance(obj[k], dict):
                        raise JavaFail("web must be object")
                else:
                    result[k] = gson_get_string(obj, k, "")
        return True, result, None
    except JavaFail as e:
        return False, None, str(e)
    except Exception as e:
        return False, None, "%s: %s" % (type(e).__name__, e)


# ---------------------------------------------------------------- 取真实产出

def load_spider():
    mod = types.ModuleType('base')
    sub = types.ModuleType('base.spider')

    class Spider:
        def __init__(self):
            self.extend = ''

    sub.Spider = Spider
    mod.spider = sub
    sys.modules['base'] = mod
    sys.modules['base.spider'] = sub

    import importlib.util
    path = sys.argv[1] if len(sys.argv) > 1 else 'xiaosa/api/hongguo.py'
    spec = importlib.util.spec_from_file_location('hg', path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def main():
    m = load_spider()
    s = m.Spider()
    s.init('')

    print("=== 1. Python 端产出（复刻 app.py encode_json）===")
    def enc(c):
        return json.dumps(c, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    home = s.homeContent(True)
    video = s.homeVideoContent()
    home_txt = enc(home)
    video_txt = enc(video)
    print("  home     len=%d class=%d list=%d" % (len(home_txt), len(home.get('class', [])), len(home.get('list', []))))
    print("  homeVideo len=%d list=%d" % (len(video_txt), len(video.get('list', []))))

    print("\n=== 2. Java 端 Gson 解析（复刻 Result.fromJson）===")
    ok_h, res_h, err_h = parse_result(home_txt)
    print("  home     -> %s" % ("OK" if ok_h else "PARSE FAIL: %s" % err_h))
    ok_v, res_v, err_v = parse_result(video_txt)
    print("  homeVideo-> %s" % ("OK" if ok_v else "PARSE FAIL: %s" % err_v))

    if ok_h:
        types_ = res_h.get('types') or []
        list_ = res_h.get('list') or []
        print("\n=== 3. 影视仓最终呈现 ===")
        print("  分类数 = %d  推荐数 = %d" % (len(types_), len(list_)))
        print("  分类名 = %s" % [t.get('type_name') for t in types_])
        if res_h.get('filters'):
            print("  filters 键 = %s" % list(res_h['filters'].keys()))

    if ok_v:
        vl = res_v.get('list') or []
        print("  homeVideo 解析出 list = %d 条" % len(vl))

    if not ok_h:
        print("\n>>> 结论：Java 端解析失败 -> Result.objectFrom 返回 empty() -> 推荐空 + 无分类")
        return 1
    print("\n>>> 结论：Java 端解析成功，本版配置/脚本在数据层无问题")
    return 0


if __name__ == '__main__':
    sys.exit(main())
