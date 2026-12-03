#!/usr/bin/env python3
"""Сборка сайта Poubelle из текстов site/content.<язык>.json и вёрстки site/template.html.
Только стандартная библиотека Python. Контракт для авторов текстов — site/AGENTS.md.

  python3 site/build.py           — проверить все тексты и собрать сайт: /<язык>/index.html, /index.html, /sitemap.xml
  python3 site/build.py --check   — только проверить, ничего не записывая
  python3 site/build.py langs     — коды языков сайта по одному в строке (порядок — как в приложении)

Код выхода 1 и список ошибок, если хоть один файл не прошёл проверку; тогда ничего не записывается.
"""
import html, json, pathlib, re, struct, sys

SITE = pathlib.Path(__file__).resolve().parent
ROOT = SITE.parent
BASE_URL = "https://matyunin.github.io/poubelle-releases/"

# Языки — тот же список и порядок (по числу носителей), что AppLanguage.all в приложении и LANGUAGES в
# scripts/l10n.py основного репозитория; release.sh сверяет их. Самоназвание и локаль для og:locale.
LANGUAGES = [
    ("en", "English", "en_US"), ("zh-Hans", "简体中文", "zh_CN"), ("hi", "हिन्दी", "hi_IN"),
    ("es", "Español", "es_ES"), ("fr", "Français", "fr_FR"), ("bn", "বাংলা", "bn_BD"),
    ("pt-BR", "Português (Brasil)", "pt_BR"), ("ru", "Русский", "ru_RU"), ("id", "Bahasa Indonesia", "id_ID"),
    ("de", "Deutsch", "de_DE"), ("ja", "日本語", "ja_JP"), ("mr", "मराठी", "mr_IN"), ("vi", "Tiếng Việt", "vi_VN"),
    ("te", "తెలుగు", "te_IN"), ("tr", "Türkçe", "tr_TR"), ("ta", "தமிழ்", "ta_IN"), ("zh-Hant", "繁體中文", "zh_TW"),
    ("ko", "한국어", "ko_KR"), ("it", "Italiano", "it_IT"), ("th", "ไทย", "th_TH"), ("pl", "Polski", "pl_PL"),
    ("uk", "Українська", "uk_UA"), ("nl", "Nederlands", "nl_NL"), ("sv", "Svenska", "sv_SE"), ("cs", "Čeština", "cs_CZ"),
    ("da", "Dansk", "da_DK"), ("fi", "Suomi", "fi_FI"), ("nb", "Norsk bokmål", "nb_NO"),
]
CODES = [c for c, _, _ in LANGUAGES]
SOURCE = "en"                                # исходный язык: с ним сверяются переводы
THEMES = ("light", "dark")
PLACEHOLDER = re.compile(r"\{[a-z]+\}")


# ---------- Проверка по JSON Schema (подмножество draft 2020-12, которым пользуется content.schema.json) ----------

def validate(value, schema, root, path="$"):
    if "$ref" in schema:                       # в 2020-12 соседние ключи ($ref + maxLength) тоже действуют
        ref = schema["$ref"]
        assert ref.startswith("#/$defs/"), ref
        rest = {k: v for k, v in schema.items() if k != "$ref"}
        errs = validate(value, root["$defs"][ref[8:]], root, path)
        return errs or validate(value, rest, root, path)
    errs = []
    t = schema.get("type")
    kinds = {"object": dict, "array": list, "string": str, "boolean": bool}
    if t == "integer":
        if not isinstance(value, int) or isinstance(value, bool):
            return [f"{path}: ожидается целое число"]
    elif t and not isinstance(value, kinds[t]):
        return [f"{path}: ожидается {t}"]
    if "const" in schema and value != schema["const"]:
        errs.append(f"{path}: должно быть {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        errs.append(f"{path}: одно из {schema['enum']}")
    if isinstance(value, str):
        if len(value.strip()) < schema.get("minLength", 0):
            errs.append(f"{path}: пустая строка")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            errs.append(f"{path}: длиннее {schema['maxLength']} символов ({len(value)})")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errs.append(f"{path}: не подходит под {schema['pattern']}")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            errs.append(f"{path}: нужно не меньше {schema['minItems']} элементов")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errs.append(f"{path}: нужно не больше {schema['maxItems']} элементов")
        if "items" in schema:
            for i, v in enumerate(value):
                errs += validate(v, schema["items"], root, f"{path}[{i}]")
    if isinstance(value, dict):
        props = schema.get("properties", {})
        for k in schema.get("required", []):
            if k not in value:
                errs.append(f"{path}: нет поля {k!r}")
        for k, v in value.items():
            if k in props:
                errs += validate(v, props[k], root, f"{path}.{k}")
            elif schema.get("additionalProperties") is False:
                errs.append(f"{path}: лишнее поле {k!r}")
    return errs


def leaves(value, path="$"):
    """Все строки документа с путями."""
    if isinstance(value, dict):
        for k, v in value.items():
            yield from leaves(v, f"{path}.{k}")
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from leaves(v, f"{path}[{i}]")
    elif isinstance(value, str):
        yield path, value


def check_against_source(content, source):
    """Подстановки {version}, {n} — те же, что в английском; число элементов списков — как в английском."""
    errs = []
    src = dict(leaves(source))
    for path, text in leaves(content):
        if path in src and sorted(PLACEHOLDER.findall(text)) != sorted(PLACEHOLDER.findall(src[path])):
            errs.append(f"{path}: подстановки {PLACEHOLDER.findall(text)} ≠ английским {PLACEHOLDER.findall(src[path])}")
    return errs


# ---------- Скриншоты ----------

def png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    if head[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"{path}: не PNG")
    return struct.unpack(">II", head[16:24])


def screenshot(lang, name, alt, errs, where):
    """Пара светлый/тёмный: assets/<язык>/<имя>-<тема>.png; если её нет — английская, затем любая другая
    (с предупреждением при сборке)."""
    for folder in dict.fromkeys([lang, SOURCE, *CODES]):
        files = {t: ROOT / "assets" / folder / f"{name}-{t}.png" for t in THEMES}
        if all(p.exists() for p in files.values()):
            if folder != lang:
                warnings.append(f"{lang}: нет assets/{lang}/{name}-*.png — показываю assets/{folder}/")
            w, h = png_size(files["light"])
            if png_size(files["dark"]) != (w, h):
                errs.append(f"{where}: у assets/{folder}/{name}-light.png и -dark.png разные размеры")
            return {"alt": alt, "light": f"../assets/{folder}/{name}-light.png",
                    "dark": f"../assets/{folder}/{name}-dark.png", "width": w, "height": h}
    errs.append(f"{where}: нет assets/<язык>/{name}-light.png и -dark.png ни для одного языка")
    return {"alt": alt, "light": "", "dark": "", "width": 0, "height": 0}


# ---------- Шаблон: {{путь}} — текст (экранируется, \n → <br>), {{{путь}}} — готовый HTML,
#            {{#each путь}}…{{/each}} — цикл ({{.}} — сам элемент), {{#if путь}}…{{else}}…{{/if}} ----------

TOKEN = re.compile(r"\{\{\{\s*([\w.@]+)\s*\}\}\}|\{\{\s*([#/]?)(each|if|else)?\s*([\w.@]*)\s*\}\}")


def parse(src):
    root, stack, pos = [], [], 0
    node = root
    for m in TOKEN.finditer(src):
        node.append(src[pos:m.start()])
        pos = m.end()
        raw, sigil, kw, name = m.groups()
        if raw:
            node.append(("raw", raw))
        elif sigil == "#":
            block = (kw, name, [], [])
            node.append(block)
            stack.append((node, block))
            node = block[2]
        elif kw == "else":
            node = stack[-1][1][3]
        elif sigil == "/":
            node = stack.pop()[0]
        else:
            node.append(("text", name))
    node.append(src[pos:])
    if stack:
        raise SyntaxError("template: незакрытый блок " + stack[-1][1][0])
    return root


def lookup(scopes, name):
    if name == ".":
        return scopes[-1]
    first, *rest = name.lstrip(".").split(".")
    for scope in ([scopes[-1]] if name.startswith(".") else reversed(scopes)):
        if isinstance(scope, dict) and first in scope:
            v = scope[first]
            for part in rest:
                v = v[part]
            return v
    raise KeyError(f"template: нет значения {name!r}")


def text(v):
    return html.escape(str(v)).replace("\n", "<br>")


def render(tree, scopes):
    out = []
    for n in tree:
        if isinstance(n, str):
            out.append(n)
        elif n[0] == "raw":
            out.append(str(lookup(scopes, n[1])))
        elif n[0] == "text":
            out.append(text(lookup(scopes, n[1])))
        elif n[0] == "each":
            for item in lookup(scopes, n[1]):
                out.append(render(n[2], scopes + [item]))
        elif n[0] == "if":
            out.append(render(n[2] if lookup(scopes, n[1]) else n[3], scopes))
    return "".join(out)


# ---------- Сборка ----------

warnings = []


def load_all():
    schema = json.loads((SITE / "content.schema.json").read_text())
    errs, contents = [], {}
    files = {p.name[len("content."):-len(".json")]: p for p in SITE.glob("content.*.json") if p.name != "content.schema.json"}
    for code in files:
        if code not in CODES:
            errs.append(f"content.{code}.json: язык {code!r} не из списка: {', '.join(CODES)}")
    if SOURCE not in files:
        errs.append(f"нет content.{SOURCE}.json — исходного текста")
        return contents, errs
    for code in [c for c in CODES if c in files]:
        name = files[code].name
        try:
            data = json.loads(files[code].read_text())
        except json.JSONDecodeError as e:
            errs.append(f"{name}: не JSON: {e}")
            continue
        e = validate(data, schema, schema)
        if not e and data["lang"] != code:
            e.append(f"$.lang: {data['lang']!r}, а файл — для {code!r}")
        contents[code] = data
        errs += [f"{name}: {x}" for x in e]
    if not errs:
        for code, data in contents.items():
            errs += [f"content.{code}.json: {x}" for x in check_against_source(data, contents[SOURCE])]
    return contents, errs


def page_context(code, data, built, errs):
    shots = {k: screenshot(code, k, v["alt"], errs, f"content.{code}.json: screenshots.{k}")
             for k, v in data["screenshots"].items()}
    names = {c: (n, loc) for c, n, loc in LANGUAGES}
    langs = [{"code": c, "name": names[c][0], "current": c == code} for c in built]
    alternates = "\n".join(
        f'<link rel="alternate" hreflang="{c}" href="{BASE_URL}{c}/">' for c in built
    ) + f'\n<link rel="alternate" hreflang="x-default" href="{BASE_URL}">'
    # Строки для скрипта страницы: история версий, размер архива, «вышла версия».
    script = {"lang": code, "langs": built, "source": SOURCE, **data["script"]}
    return {
        **data, "shots": shots, "langs": langs, "current_name": names[code][0],
        "og_locale": names[code][1], "url": f"{BASE_URL}{code}/", "base_url": BASE_URL,
        "alternates": alternates,
        "script_json": json.dumps(script, ensure_ascii=False).replace("</", "<\\/"),
    }


def redirect_page(built):
    """Корень сайта: выбор языка — сохранённый на сайте, иначе по языкам браузера, иначе английский."""
    links = "\n".join(f'<li><a href="{c}/" hreflang="{c}" lang="{c}">{html.escape(n)}</a></li>'
                      for c, n, _ in LANGUAGES if c in built)
    alternates = "\n".join(f'<link rel="alternate" hreflang="{c}" href="{BASE_URL}{c}/">' for c in built)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Poubelle</title>
<meta name="color-scheme" content="dark light">
<link rel="icon" href="assets/favicon.png">
{alternates}
<link rel="alternate" hreflang="x-default" href="{BASE_URL}">
<script>
(() => {{
  const langs = {json.dumps(built)};
  {PICK_JS}
  let saved = null;
  try {{ saved = localStorage.getItem("poubelle.lang"); }} catch (e) {{}}
  const lang = langs.includes(saved) ? saved : pick(navigator.languages || [navigator.language], langs) || "{SOURCE}";
  location.replace(lang + "/" + location.search + location.hash);
}})();
</script>
<noscript><meta http-equiv="refresh" content="0; url={SOURCE}/"></noscript>
<style>body{{font:16px/1.5 -apple-system,system-ui,sans-serif;margin:40px;color:#55556a}}a{{color:inherit}}</style>
</head>
<body>
<ul>
{links}
</ul>
</body>
</html>
"""


# Сопоставление языка браузера с языком сайта; тот же код — в шаблоне (переключатель ставит язык браузера первым).
PICK_JS = """const pick = (prefs, langs) => {
    const has = (c) => langs.includes(c) ? c : null;
    for (const raw of prefs) {
      const t = String(raw).toLowerCase(), base = t.split("-")[0];
      const exact = langs.find((c) => c.toLowerCase() === t);
      if (exact) return exact;
      if (base === "zh") { const c = /hant|-tw|-hk|-mo/.test(t) ? "zh-Hant" : "zh-Hans"; if (has(c)) return c; continue; }
      if (base === "pt") { if (has("pt-BR")) return "pt-BR"; continue; }
      if (base === "no" || base === "nn" || base === "nb") { if (has("nb")) return "nb"; continue; }
      const prefix = langs.find((c) => c.toLowerCase().split("-")[0] === base);
      if (prefix) return prefix;
    }
    return null;
  };"""


def sitemap(built):
    alt = "".join(f'\n    <xhtml:link rel="alternate" hreflang="{c}" href="{BASE_URL}{c}/"/>' for c in built)
    urls = "".join(f"\n  <url>\n    <loc>{BASE_URL}{c}/</loc>{alt}\n  </url>" for c in built)
    return (f'<?xml version="1.0" encoding="utf-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
            f'xmlns:xhtml="http://www.w3.org/1999/xhtml">{urls}\n</urlset>\n')


def main(argv):
    if argv[:1] == ["langs"]:
        print("\n".join(CODES))
        return 0
    check = "--check" in argv
    contents, errs = load_all()
    built = [c for c in CODES if c in contents]
    tree = parse((SITE / "template.html").read_text().replace("/*PICK_JS*/", PICK_JS))
    pages = {}
    if not errs:
        for code in built:
            ctx = page_context(code, contents[code], built, errs)
            try:
                pages[code] = render(tree, [ctx])
            except KeyError as e:
                errs.append(f"content.{code}.json: {e.args[0]}")
    for w in dict.fromkeys(warnings):
        print(f"  ! {w}", file=sys.stderr)
    if errs:
        print("Сайт не собран:", *errs, sep="\n  ✗ ", file=sys.stderr)
        return 1
    missing = [c for c in CODES if c not in contents]
    if missing:
        print(f"  ! страниц ещё нет: {' '.join(missing)}", file=sys.stderr)
    if check:
        print(f"  сайт: тексты в порядке ({len(built)} из {len(CODES)} языков)")
        return 0
    for code, page in pages.items():
        (ROOT / code).mkdir(exist_ok=True)
        (ROOT / code / "index.html").write_text(page)
    (ROOT / "index.html").write_text(redirect_page(built))
    (ROOT / "sitemap.xml").write_text(sitemap(built))
    print(f"  сайт собран: {' '.join(built)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
