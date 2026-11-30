"""Offline end-to-end via the same ASGI handlers. All material strings below are authored fixtures."""

import json
import re
import time
import pytest
from fastapi.testclient import TestClient

import server
import store
import tutor

FIRST = "课堂实验记录只使用代号青禾。本节把共享电子对用作共价键模型的教学例子。"
SECOND = "替换后的课堂记录使用代号松石。本节练习原子序数的含义。"


@pytest.fixture
def clients(tmp_path, monkeypatch):
    monkeypatch.setenv("ZHIDA_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("COOKIE_SECURE", "0")

    def stub(messages, **params):
        body = json.loads(messages[-1]["content"])
        material = body["materials"][0]
        # Simulate a provider only for schema / permissions / lifecycle tests.
        ref = {"id": material["id"], "span": 1}
        if params["purpose"] == "exercise":
            form = body["type"]
            opts = {
                "判断题": ["正确", "错误"],
                "选择题": ["甲", "乙", "丙", "丁"],
                "概念简答": [],
            }[form]
            return json.dumps(
                {
                    "question": "课堂资料记录了概念的定义。"
                    if form == "判断题"
                    else "课堂资料的记录是什么？",
                    "options": opts,
                    "answer": opts[0] if opts else "参考资料",
                    "steps": "定位并解释选段。",
                    "pitfall": "核实模型适用范围。",
                    "refs": [ref],
                }
            )
        return json.dumps(
            {
                "claims": [
                    {
                        "kind": "资料明确记载",
                        "claim": "课程资料给出记录。",
                        "refs": [ref],
                    }
                ]
            }
        )

    monkeypatch.setattr(tutor.billing, "chat", stub)
    with TestClient(server.app) as a, TestClient(server.app) as b:
        for c, name in ((a, "甲组同学"), (b, "乙组同学")):
            assert c.post(
                "/api/register",
                json={"username": name, "password": "private-test-fixture"},
            ).is_success
        yield a, b


def upload(c, text=FIRST, chapters=("1.3",), name="课堂记录.md"):
    r = c.post(
        "/api/docs",
        data={"kind": "teacher", "chapters": json.dumps(chapters)},
        files={"file": (name, text.encode())},
    )
    assert r.is_success, r.text
    return r.json()["id"]


def ready(c, id):
    for _ in range(160):
        item = next(d for d in c.get("/api/docs").json() if d["id"] == id)
        if item["chunks"]:
            return item
        if item["status"] == "failed":
            pytest.fail(item["detail"])
        time.sleep(0.05)
    pytest.fail(f"导入未完成 {item}")


def test_two_accounts_and_document_lifecycle(clients):
    a, b = clients
    i = upload(a)
    first = ready(a, i)
    assert upload(a) == i
    assert first["chapters"] == ["1.3"]
    assert b.get(f"/api/docs/{i}/file").status_code == 404
    assert b.patch(f"/api/docs/{i}", json={"name": "越权"}).status_code == 404
    assert b.delete(f"/api/docs/{i}").status_code == 404
    assert not b.get("/api/docs").json()
    assert a.get(f"/api/docs/{i}/file").content == FIRST.encode()
    question = {"question": "青禾课堂如何解释共享电子对？"}
    msg = a.post("/api/ask", json=question).json()
    assert msg["status"] == "answered", msg
    assert msg["evidence"][0]["quote"] in FIRST
    assert b.post("/api/ask", json=question).json()["status"] == "insufficient"
    assert b.get("/api/threads/" + str(msg["thread_id"])).status_code == 404
    assert (
        b.post(
            "/api/notes",
            json={"source": {"thread_id": msg["thread_id"], "message_index": 1}},
        ).status_code
        == 404
    )
    updated = a.post(
        f"/api/docs/{i}/version", files={"file": ("课堂记录.md", SECOND.encode())}
    )
    assert updated.is_success, updated.text
    ready(a, i)
    prior = a.get("/api/threads/" + str(msg["thread_id"])).json()["messages"][-1][
        "evidence"
    ][0]
    assert prior["quote"] in FIRST and prior["version"] == first["version"]
    assert a.delete(f"/api/docs/{i}").is_success
    with store.database() as db:
        import retrieval

        uid = a.get("/api/me").json()["id"]
        assert not retrieval.safe_rows(db, uid, retrieval.chapters(db, uid))
    assert a.get(f"/api/docs/{i}/file").status_code == 404


def test_scope_excludes_before_rank_and_temporary_expansion(clients):
    a, _ = clients
    ready(a, upload(a))
    ready(
        a,
        upload(
            a, "一份跨章说明，引用了电子共享以及结构关系。", ["1.3", "2.1"], "跨章.txt"
        ),
    )
    ready(a, upload(a, "未分配材料含有青禾的课程资料。", [], "待定.txt"))
    assert a.put(
        "/api/scope", json={"levels": {"1.3": "不涉及", "2": "重点", "3": "带过"}}
    ).is_success
    tree = {str(c["id"]): c["level"] for c in a.get("/api/chapters").json()}
    assert tree["2.1"] == "重点" and tree["3.1"] == "带过"
    assert (
        a.post("/api/ask", json={"question": "解释化学键"}).json()["status"] == "scope"
    )
    assert (
        a.post("/api/ask", json={"question": "青禾的记录是什么"}).json()["status"]
        == "insufficient"
    )
    assert (
        a.post("/api/ask", json={"question": "解释化学键", "expand": True}).json()[
            "status"
        ]
        == "answered"
    )
    assert (
        a.post(
            "/api/exercises", json={"type": "判断题", "chapter_id": "1.3"}
        ).status_code
        == 400
    )
    assert (
        a.post("/api/ask", json={"question": "解释化学键"}).json()["status"] == "scope"
    )


def test_notes_tasks_exercises_survive_new_session(clients):
    a, b = clients
    ready(a, upload(a))
    p = a.post(
        "/api/notes", json={"title": "课程笔记", "tags": ["第一周"], "favorite": True}
    ).json()
    child = a.post(
        "/api/notes",
        json={
            "title": "章节页",
            "parent_id": p["id"],
            "blocks": [{"type": "todo", "text": "核对定义", "checked": False}],
        },
    ).json()
    url = "/api/notes/" + str(p["id"])
    assert a.patch(url, json={"title": "修订", "revision": p["revision"]}).is_success
    assert (
        a.patch(url, json={"title": "旧标签", "revision": p["revision"]}).status_code
        == 409
    )
    assert (
        a.patch(url, json={"parent_id": child["id"], "revision": 2}).status_code == 400
    )
    assert not b.get("/api/notes").json()
    t = a.post("/api/tasks", json={"title": "第三次复习", "chapter_id": "1.3"}).json()
    assert a.patch(f"/api/tasks/{t['id']}", json={"done": True}).json()["done"]
    for form in ("判断题", "概念简答", "选择题"):
        res = a.post("/api/exercises", json={"type": form, "chapter_id": "1.3"})
        assert res.is_success, res.text
        e = res.json()
        assert "answer" not in e and "steps" not in e
        url = f"/api/exercises/{e['id']}"
        assert b.post(url + "/attempt", json={"response": "错误"}).status_code == 404
        resp = "自己的表述" if not e["options"] else e["options"][-1]
        sol = a.post(url + "/attempt", json={"response": resp}).json()
        assert sol["grade"] == ("错误" if e["options"] else "自评")
        assert sol["evidence"] and sol["answer"]
        assert a.patch(url, json={"wrong": True}).is_success
        assert (
            a.post("/api/notes", json={"source": {"exercise_id": e["id"]}}).json()[
                "source"
            ]["origin"]
            == "系统生成题"
        )
    a.post("/api/logout")
    assert a.get("/api/tasks").status_code == 401
    assert a.post(
        "/api/login", json={"username": "甲组同学", "password": "private-test-fixture"}
    ).is_success
    assert a.get("/api/tasks").json()[0]["done"]
    assert len(a.get("/api/exercises").json()) == 3
    assert a.delete("/api/notes/" + str(p["id"])).is_success
    assert (
        next(n for n in a.get("/api/notes").json() if n["id"] == child["id"])[
            "parent_id"
        ]
        is None
    )


def test_upload_policy_and_origin(clients):
    a, _ = clients
    assert (
        a.post(
            "/api/tasks",
            json={"title": "跨站"},
            headers={"Origin": "https://other.invalid"},
        ).status_code
        == 403
    )
    assert a.post("/api/docs", files={"file": ("x.ppt", b"abc")}).status_code == 400
    assert (
        a.post(
            "/api/docs", data={"kind": "textbook"}, files={"file": ("x.txt", b"abc")}
        ).status_code
        == 400
    )
    assert a.post("/api/docs", files={"file": ("x.txt", b"")}).status_code == 400
    assert a.post("/api/tasks", json={"user_id": 1, "title": "覆盖"}).status_code == 422
    r = a.post("/api/docs", files={"file": ("../../path.txt", "这是课堂记录".encode())})
    assert r.is_success and r.json()["name"] == "path.txt", r.text


def test_quote_verifier_rejects_wrong_page_or_fake_text():
    rows = [{"text": "丁烷在课堂中用于介绍构象。"}]
    for ref in (
        {"id": 0, "quote": "丁烷在课堂中"},
        {"id": 1, "quote": "完全不同的解释"},
        {"id": True, "quote": "丁烷在课堂中"},
    ):
        with pytest.raises(ValueError):
            tutor.evidence_for(rows, ref, 1, "结论")


def test_source_text_is_data_and_scope_filters_cross_references(clients, monkeypatch):
    a, _ = clients
    ready(
        a,
        upload(
            a,
            "本页解释轨道方向，也明确讨论化学键。额外注记是普通课程文字。",
            ["2.1"],
            "补充.txt",
        ),
    )
    assert a.put("/api/scope", json={"levels": {"1.3": "不涉及"}}).is_success
    assert (
        a.post("/api/ask", json={"question": "额外注记是什么？"}).json()["status"]
        == "insufficient"
    )
    a.put("/api/scope", json={"levels": {"1.3": "常规"}})
    original = tutor.billing.chat

    def checked(messages, **args):
        assert (
            len(messages) == 2
            and messages[0]["role"] == "system"
            and messages[1]["role"] == "user"
        )
        assert "额外注记" not in messages[0]["content"]
        assert (
            "额外注记"
            in json.loads(messages[1]["content"])["materials"][0]["passages"][0]["text"]
        )
        return original(messages, **args)

    monkeypatch.setattr(tutor.billing, "chat", checked)
    assert (
        a.post("/api/ask", json={"question": "额外注记是什么？"}).json()["status"]
        == "answered"
    )


def test_exercise_requires_an_available_illustration(clients, monkeypatch):
    import exercise_figures
    from materials_layout import UPPER_SHA

    stem = "观察图 5–19，辨认其中的峰。"
    quote = "图5-19是对苯二甲酸的红外光谱图。"
    assert exercise_figures.lookup(stem, UPPER_SHA, 154, quote)
    assert not exercise_figures.lookup(stem, UPPER_SHA, 155, quote)
    assert not exercise_figures.lookup(stem, "other-edition", 154, quote)
    assert not exercise_figures.lookup(stem + "再比较图5-18。", UPPER_SHA, 154, quote)
    a, b = clients
    source = (
        "请观察图5-19，判断对苯二甲酸的红外光谱，并结合其中标示的吸收峰比较不同区域。"
    )
    ready(a, upload(a, source, ["5.7"], "看图题.txt"))
    result = a.post("/api/exercises", json={"type": "选择题", "chapter_id": "5.7"})
    # A model may create an independent question from the text; the fallback must
    # not repeat the unseen diagram reference when the model requires an image.
    assert result.is_success, result.text
    assert not exercise_figures.needs_figure(result.json()["question"])
    assert b.get(f"/api/exercises/{result.json()['id']}/figure.png").status_code == 404
    monkeypatch.setattr(
        tutor.billing,
        "chat",
        lambda *args, **kwargs: json.dumps(
            {
                "question": "下图所示的吸收峰属于什么基团？",
                "options": ["甲", "乙", "丙", "丁"],
                "correct_index": 0,
                "answer": "甲",
                "steps": "看吸收峰。",
                "pitfall": "留意单位。",
            }
        ),
    )
    blocked = a.post("/api/exercises", json={"type": "选择题", "chapter_id": "5.7"})
    assert blocked.status_code == 400
    assert not any(
        exercise_figures.needs_figure(x["question"])
        for x in a.get("/api/exercises").json()
    )


def test_local_reading_exercise_has_real_source_when_model_is_unavailable(
    clients, monkeypatch
):
    a, _ = clients
    ready(a, upload(a))

    def offline(*args, **kwargs):
        raise tutor.billing.BillingError("离线验收")

    monkeypatch.setattr(tutor.billing, "chat", offline)
    res = a.post("/api/exercises", json={"type": "选择题", "chapter_id": "1.3"})
    assert res.is_success, res.text
    q = res.json()
    assert (
        "本地原文辨析" in q["origin"] and len(q["options"]) == 4 and "answer" not in q
    )
    sol = a.post(
        f"/api/exercises/{q['id']}/attempt", json={"response": q["options"][0]}
    ).json()
    assert sol["evidence"][0]["quote"] in FIRST and sol["answer"] in FIRST


def test_weights_rank_identical_text_and_propagate_to_prompt(monkeypatch):
    import retrieval

    monkeypatch.setattr(retrieval.vectors, "scores", lambda *args: {})
    levels = ["带过", "重点", "常规"]
    chapters = [
        {"id": str(i), "title": "学习章节", "parent_id": None, "level": w}
        for i, w in enumerate(levels)
    ]
    rows = [
        dict(
            id=i,
            doc_id=i,
            text="课堂实验会记录化学键的数据。",
            page=1,
            parent_id=i,
            sha256=str(i),
            kind="teacher",
            quality="",
            chapters=[str(i)],
            chapter_id=str(i),
        )
        for i in range(3)
    ]
    ordered = retrieval.rank(None, "课堂实验", rows, chapters)
    assert [r["id"] for r in ordered] == [1, 2, 0]
    view = tutor.model_context(ordered, {c["id"]: c["level"] for c in chapters})
    assert [r["course_level"] for r in view] == ["重点", "常规", "带过"]


def test_formula_cannot_be_reconstructed_from_garbled_ocr():
    assert tutor.unconfirmed_symbols(
        "通式为 CnH2n。", [{"quality": "扫描 OCR 转写", "quote": "通式写作 C,Hzn。"}]
    )
    assert not tutor.unconfirmed_symbols(
        "这里的分子式是 CH4。",
        [{"quality": "扫描 OCR 转写", "quote": "其分子式为 CH₄。"}],
    )


def test_ocr_does_not_silently_restore_a_charge():
    assert tutor.unconfirmed_symbols(
        "释放H⁺。", [{"quality": "扫描 OCR 转写", "quote": "释放 H' 的物质。"}]
    )
    assert not tutor.unconfirmed_symbols(
        "带有HO⁻。", [{"quality": "OCR", "quote": "离子为 HO−。"}]
    )


def test_functional_groups_use_grounded_rules_for_each_given_structure(
    clients, monkeypatch
):
    a, b = clients
    acid = "分子中具有羧基（—COOH）的化合物称为羧酸。羧基是羧酸的官能团。"
    ester = "酰基与烃氧基相连称为羧酸酯。"
    ready(a, upload(a, acid, ["11"], "羧酸.md"))
    ready(a, upload(a, ester, ["12.1"], "酯.md"))

    def model_must_not_be_called(*args, **kwargs):
        pytest.fail("规则题无需模型")

    monkeypatch.setattr(tutor.billing, "chat", model_must_not_be_called)
    q = {
        "question": "指出下列化合物中各含哪些官能团：\nCH₃COOH\n\u200b\t\nCH₃COOCH₂CH₃",
        "mode": "solve",
    }
    first = a.post("/api/ask", json=q).json()
    assert first["status"] == "answered", first
    assert "CH3COOH 含有羧基" in first["text"]
    assert "CH3COOCH2CH3 含有酯基" in first["text"]
    assert all(e["quote"] in acid + ester for e in first["evidence"])
    independent = b.post("/api/ask", json=q).json()
    assert independent["status"] == "answered" and not independent["evidence"]
    a.put("/api/scope", json={"levels": {"12.1": "不涉及"}}).raise_for_status()
    partial = a.post("/api/ask", json=q).json()
    assert partial["status"] == "partial" and "酯基" not in partial["text"]
    assert len(partial["evidence"]) == 1
    assert a.post("/api/ask", json={**q, "expand": True}).json()["status"] == "answered"


def test_failed_citation_does_not_erase_separate_verified_claim(clients, monkeypatch):
    a, _ = clients
    ready(a, upload(a))

    def bad_second(*args, **kwargs):
        return json.dumps(
            {
                "claims": [
                    {
                        "kind": "资料明确记载",
                        "claim": "核对得到课堂记录。",
                        "refs": [{"id": "1", "span": "1"}],
                    },
                    {
                        "kind": "根据资料推导",
                        "claim": "无依据内容。",
                        "refs": [{"id": 1, "span": 99}],
                    },
                ]
            }
        )

    monkeypatch.setattr(tutor.billing, "chat", bad_second)
    res = a.post("/api/ask", json={"question": "青禾课堂有什么记录？"}).json()
    assert res["status"] == "partial"
    assert "核对得到课堂记录" in res["text"] and "无依据内容" not in res["text"]
    assert res["evidence"][0]["n"] == 1 and res["evidence"][0]["quote"] in FIRST


def test_given_formula_is_not_an_ocr_restoration():
    evidence = [{"quality": "OCR", "quote": "羧基是羧酸的官能团。"}]
    assert not tutor.unconfirmed_symbols("CH3COOH 含有羧基。", evidence, "分析 CH₃COOH")
    assert tutor.unconfirmed_symbols("CH3COONa 含有羧基。", evidence, "分析 CH₃COOH")
    assert not tutor.functional_groups.identify("C2H6O 含有哪些官能团？")
    assert not tutor.functional_groups.identify("指出 CH3COOH 官能团，并写出反应。")


def test_optional_ocr_formula_does_not_mask_a_textual_definition(clients, monkeypatch):
    a, _ = clients
    ready(a, upload(a))
    with store.database() as db:
        db.execute("UPDATE m_chunks SET quality='扫描 OCR 转写'")

    def stub(*args, **kwargs):
        return json.dumps(
            {
                "claims": [
                    {
                        "kind": "根据资料推导",
                        "claim": "依据是只含有一个环。其通式为 CnH2n。",
                        "refs": [{"id": 1, "span": 1}],
                    }
                ]
            }
        )

    monkeypatch.setattr(tutor.billing, "chat", stub)
    res = a.post("/api/ask", json={"question": "课堂实验记录里如何判断？"}).json()
    assert (
        res["status"] == "answered"
        and "只含有一个环" in res["text"]
        and "CnH2n" not in res["text"]
    )
    res = a.post("/api/ask", json={"question": "课堂实验记录里分子式是什么？"}).json()
    assert res["status"] == "review" and "CnH2n" not in res["text"]


def test_equation_can_be_derived_from_textual_ocr_evidence(clients, monkeypatch):
    a, _ = clients
    ready(a, upload(a, "羧酸和醇发生酯化，产生酯和水。", ["12.1"], "酯化规则.txt"))
    with store.database() as db:
        db.execute("UPDATE m_chunks SET quality='扫描 OCR 转写'")
    equation = "CH3COOH + CH3CH2OH ⇌ CH3COOCH2CH3 + H2O"

    def model(*args, **kwargs):
        return json.dumps(
            {
                "claims": [
                    {
                        "kind": "根据资料推导",
                        "claim": "乙酸和乙醇酯化生成乙酸乙酯和水。",
                        "equation": equation,
                        "refs": [{"id": 1, "span": 1}],
                    }
                ]
            }
        )

    monkeypatch.setattr(tutor.billing, "chat", model)
    q = {"question": "写出乙酸和乙醇酯化的方程式。", "mode": "solve"}
    resolved = a.post("/api/ask", json=q).json()
    assert resolved["status"] == "answered" and equation in resolved["text"], resolved
    assert resolved["evidence"][0]["quote"] == "羧酸和醇发生酯化，产生酯和水。"
    equation = "CH3COOH + CH3CH2OH → CH3COOCH2CH3"
    unresolved = a.post("/api/ask", json=q).json()
    assert (
        unresolved["status"] == "partial"
        and "未通过原子或电荷守恒检查" in unresolved["text"]
    )
    assert (
        equation not in unresolved["text"] and "生成乙酸乙酯和水" in unresolved["text"]
    )


def test_equation_checker_handles_bond_marks_parentheses_and_charges():
    import equations

    for good in (
        "CH2=CH2 + H2 → CH3CH3",
        "2 (CH3)2CHOH + O2 → 2 (CH3)2CO + 2 H2O",
        "2 H⁺ + CO₃²⁻ → CO₂ + H₂O",
    ):
        assert equations.checked_equation(good) == (good, "")
    assert equations.checked_equation("2 H⁺ → H2")[1] == "unbalanced"
    assert equations.checked_equation("RCOOH + R'OH → RCOOR' + H2O")[1] == "unsupported"


def test_question_attachments_are_private_and_can_be_the_entire_prompt(
    clients, monkeypatch
):
    import io
    import pymupdf
    from docx import Document

    a, b = clients
    ready(a, upload(a))
    word = Document()
    word.add_paragraph("请解释青禾课堂记录中的共享电子对。")
    word_bytes = io.BytesIO()
    word.save(word_bytes)
    with pymupdf.open() as doc:
        p = doc.new_page()
        p.insert_text((50, 60), "Explain shared electron pairs.")
        pdf = doc.tobytes()
    uploaded = []
    originals = [("题单.docx", word_bytes.getvalue()), ("另一道题.pdf", pdf)]
    for name, content in originals:
        res = a.post("/api/question-attachments", files={"file": (name, content)})
        assert res.is_success, res.text
        uploaded.append(res.json())
        assert res.json()["ocr"] is False
    assert (
        "青禾" in uploaded[0]["preview"] and "electron pairs" in uploaded[1]["preview"]
    )
    ids = [v["id"] for v in uploaded]
    assert (
        b.post("/api/ask", json={"mode": "solve", "attachment_ids": ids}).status_code
        == 404
    )
    assert b.get(f"/api/question-attachments/{ids[0]}/file").status_code == 404
    assert a.get(f"/api/question-attachments/{ids[0]}/file").content == originals[0][1]

    original = tutor.billing.chat

    def check_model(messages, **kwargs):
        body = json.loads(messages[-1]["content"])
        assert body["question_files"][0]["text"] == "请解释青禾课堂记录中的共享电子对。"
        assert "解释青禾" not in messages[0]["content"]
        assert all(
            "解释青禾" not in p["text"]
            for hit in body["materials"]
            for p in hit["passages"]
        )
        return original(messages, **kwargs)

    monkeypatch.setattr(tutor.billing, "chat", check_model)
    asked = a.post("/api/ask", json={"mode": "solve", "attachment_ids": ids}).json()
    assert asked["status"] == "answered", asked
    history = a.get(f"/api/threads/{asked['thread_id']}").json()["messages"]
    assert [v["id"] for v in history[0]["attachments"]] == ids
    assert not history[1]["attachments"]
    assert b.delete(f"/api/question-attachments/{ids[0]}").status_code == 404
    assert a.delete(f"/api/question-attachments/{ids[0]}").status_code == 400


@pytest.mark.parametrize(("ext", "format"), [("png", "PNG"), ("tiff", "TIFF")])
def test_question_attachment_image_routes_to_local_ocr(
    clients, monkeypatch, ext, format
):
    import io
    from PIL import Image
    import question_files

    a, _ = clients
    image = io.BytesIO()
    Image.new("RGB", (500, 300), "white").save(image, format)

    def ocr(pdf, cache, page, *, binary_dir):
        assert pdf.suffix == ".pdf" and pdf.exists() and page == 1
        return [{"text": "题目请解释共价键。"}], "本地 OCR"

    monkeypatch.setattr(question_files.materials_parse, "ocr_rows", ocr)
    res = a.post(
        "/api/question-attachments", files={"file": (f"图题.{ext}", image.getvalue())}
    )
    assert res.is_success and res.json()["ocr"] and "共价键" in res.json()["preview"]
    assert a.delete(f"/api/question-attachments/{res.json()['id']}").is_success
    assert (
        a.post(
            "/api/question-attachments", files={"file": ("图题.jpg", image.getvalue())}
        ).status_code
        == 400
    )
    assert (
        a.post(
            "/api/question-attachments", files={"file": ("旧试卷.doc", b"nonempty")}
        ).status_code
        == 400
    )


def test_workspace_html_loads_versioned_styles_and_module_imports(clients):
    a, _ = clients
    page = a.get("/")
    assert page.headers["cache-control"] == "no-store"
    revision = re.search(r'src="(/assets/[a-f0-9]{16})/app\.js"', page.text)[1]
    assert f'href="{revision}/style.css"' in page.text
    assert revision in a.get("/index.html").text
    assert a.get(f"{revision}/style.css").headers["cache-control"].endswith("immutable")
    assert "answerContent" in a.get(f"{revision}/app.js").text
    assert a.get(f"{revision}/question-clipboard.js").is_success
    assert a.get("/app.js").headers["cache-control"] == "no-cache"


def test_equation_written_in_model_prose_is_still_checked(clients, monkeypatch):
    a, _ = clients
    ready(a, upload(a, "羧酸和醇发生酯化，产生酯和水。", ["12.1"], "酯化.txt"))
    equation = "CH3COOH + CH3CH2OH ⇌ CH3COOCH2CH3 + H2O"

    def model(*args, **kwargs):
        return json.dumps(
            {
                "claims": [
                    {
                        "kind": "根据资料推导",
                        "claim": f"方程式为：{equation}。",
                        "refs": [{"id": 1, "span": 1}],
                    }
                ]
            }
        )

    monkeypatch.setattr(tutor.billing, "chat", model)
    q = {"question": "写出乙酸和乙醇酯化的方程式。", "mode": "solve"}
    valid = a.post("/api/ask", json=q).json()
    assert valid["status"] == "answered" and valid["text"].count(equation) == 1
    equation = "CH3COOH + CH3CH2OH → CH3COOCH2CH3"
    invalid = a.post("/api/ask", json=q).json()
    assert (
        invalid["status"] == "partial" and "未通过原子或电荷守恒检查" in invalid["text"]
    )
    assert equation not in invalid["text"]


def test_saved_arndt_eistert_question_gets_example_without_changing_grade(
    clients, monkeypatch
):
    a, b = clients
    text = "Arndt-Eistert 反应经 Wolff 重排生成比原料多一个碳原子的羧酸。"
    ready(a, upload(a, text, ["14.14"], "课堂例题.txt"))

    def model(*args, **kwargs):
        if kwargs["purpose"] != "exercise":
            pytest.fail("已有可靠出处的例题不需要额外模型调用")
        return json.dumps(
            {
                "question": "Arndt–Eistert 反应前后羧酸的碳原子数有什么变化？",
                "answer": "多一个碳原子",
                "options": ["不变", "多一个碳原子", "少一个碳原子", "多两个碳原子"],
                "steps": "找出材料中的句子。",
                "pitfall": "回看材料。",
            }
        )

    monkeypatch.setattr(tutor.billing, "chat", model)
    q = a.post("/api/exercises", json={"chapter_id": "14.14", "type": "选择题"}).json()
    url = f"/api/exercises/{q['id']}"
    assert "example" not in q
    assert a.post(url + "/explain").status_code == 409
    assert b.post(url + "/explain").status_code == 404
    solved = a.post(url + "/attempt", json={"response": "不变"}).json()
    assert solved["grade"] == "错误" and solved["answer"] == "多一个碳原子"
    with store.database() as db:
        db.execute("UPDATE exercises SET grade='需复习' WHERE id=?", (q["id"],))
    historical = next(x for x in a.get("/api/exercises").json() if x["id"] == q["id"])
    assert historical["grade"] == "错误" and historical["wrong"]

    assert solved["example"]["count_carbons"]
    assert [s["carbons"] for s in solved["example"]["structures"]] == [3, 4]
    assert "紧挨羧基" in solved["steps"] and "找出材料" not in solved["steps"]
    assert solved["evidence"][0]["quote"] == text
    note = a.post("/api/notes", json={"source": {"exercise_id": q["id"]}}).json()
    assert "丁酸" in note["source"]["text"]


def test_exercise_can_add_and_reuse_a_grounded_example(clients, monkeypatch):
    a, b = clients
    text = "含羧基的羧酸与含羟基的醇反应生成酯和水，这类反应称为羧酸的酯化反应。"
    ready(a, upload(a, text, ["11.7"], "课堂规则.txt"))
    q = a.post("/api/exercises", json={"chapter_id": "11.7", "type": "选择题"}).json()
    url = f"/api/exercises/{q['id']}"
    answer = a.post(url + "/attempt", json={"response": q["options"][0]}).json()
    calls = []

    def explanation(messages, **kwargs):
        calls.append(kwargs["purpose"])
        request = json.loads(messages[1]["content"])
        assert request["references"][0]["text"] == text
        return json.dumps(
            {
                "steps": "先找羧酸和醇，再观察产物里的酯键。",
                "pitfall": "醇的羟基与产物中的酯键含义不同。",
                "example": {
                    "setup": "观察乙酸与乙醇酯化。",
                    "reason": "生成乙酸乙酯和水。",
                    "structures": [{"label": "乙酸", "formula": "CH3C(=O)OH"}],
                    "equation": "CH3COOH + CH3CH2OH ⇌ CH3COOCH2CH3 + H2O",
                },
            }
        )

    monkeypatch.setattr(tutor.billing, "chat", explanation)
    assert b.post(url + "/explain").status_code == 404
    out = a.post(url + "/explain").json()
    assert out["grade"] == answer["grade"] and out["answer"] == answer["answer"]
    assert out["example"]["equation"].endswith(" + H2O")
    assert a.post(url + "/explain").json()["example"] == out["example"]
    assert a.get("/api/exercises").json()[0]["example"] == out["example"]
    assert calls == ["exercise_explain"]


def test_example_without_readable_structures_rejects_dangling_figure_references():
    import exercise_teaching

    value = {
        "setup": "看环之间怎样连接。",
        "structures": [{"label": "连接的环", "formula": "R–R"}],
        "reason": "第一个结构只有一根连接两个环的单键。",
    }
    assert exercise_teaching.example_view(value) is None
    value["reason"] = "两个环己基通过一根单键连接，两个环没有共用碳原子。"
    assert exercise_teaching.example_view(value)["structures"] == []


@pytest.mark.parametrize(
    "stem",
    [
        "环扩大得到的产物是什么？",
        "环扩大得到的产物是什么",
        "请说明为什么会扩环。",
        "环扩大得到的产物有几个碳原子？",
        "产物是环庚三烯还是环庚烷",
        "产物为____。",
        "判断下列说法：\n扩环的产物是什么？",
    ],
)
def test_open_ended_questions_do_not_pass_judgement_validation(stem):
    import exercise_teaching

    assert not exercise_teaching.judgement_statement(stem)
    assert exercise_teaching.judgement_statement("此反应通过扩环得到环庚三烯。")
    assert exercise_teaching.judgement_statement("此反应通过扩环得到环庚三烯，对吗？")


def test_new_judgement_rejects_model_open_question_and_uses_safe_fallback(
    clients, monkeypatch
):
    a, _ = clients
    ready(a, upload(a))

    def open_question(*args, **kwargs):
        return json.dumps(
            {
                "question": "课堂记录中的官能团是什么？",
                "options": ["正确", "错误"],
                "answer": "正确",
                "steps": "查阅课程记录。",
                "pitfall": "注意记录文字。",
            }
        )

    monkeypatch.setattr(tutor.billing, "chat", open_question)
    r = a.post("/api/exercises", json={"type": "判断题", "chapter_id": "1.3"})
    assert r.is_success, r.text
    shown = r.json()
    assert "题干与判断选项不匹配" in shown["generation_note"]
    assert shown["question"].startswith("下面这段文字明确使用了")
    assert shown["options"] == ["正确", "错误"] and "answer" not in shown


def test_saved_bad_judgements_are_repaired_or_blocked(clients):
    import retrieval

    a, b = clients
    fact = "单线态亚甲基卡宾与苯发生加成反应，环扩大得到环庚三烯。"
    ready(a, upload(a, fact, ["8.8"], "扩环教材测试.txt"))
    uid = a.get("/api/me").json()["id"]
    with store.database() as db:
        hit = next(
            r
            for r in retrieval.safe_rows(db, uid, retrieval.chapters(db, uid))
            if fact in r["text"]
        )
        ev = tutor.evidence_for(
            [{**hit, "kind": "textbook"}], {"id": 1, "quote": fact}, 1, "环扩大产物"
        )
        basic = {
            "type": "判断题",
            "options": ["正确", "错误"],
            "answer": "正确",
            "steps": "图示解释。",
            "pitfall": "注意术语。",
            "evidence": [ev],
        }
        broken = []
        for q in (
            "单线态亚甲基卡宾与苯反应，环扩大得到的产物是什么？",
            "这段材料的产物是什么？",
        ):
            broken.append(
                db.execute(
                    "INSERT INTO exercises(uid,chapter_id,payload,attempted,response,grade) VALUES(?,?,?,?,?,?)",
                    (
                        uid,
                        "8.8",
                        json.dumps({**basic, "question": q}, ensure_ascii=False),
                        1,
                        "正确",
                        "正确",
                    ),
                ).lastrowid
            )
    with store.database() as db:
        server.repair_stored_judgements(db)
    with store.database() as db:
        server.repair_stored_judgements(db)
        rev = db.execute(
            "SELECT previous_attempted,previous_response,previous_grade FROM exercise_revisions WHERE exercise_id=?",
            (broken[0],),
        ).fetchone()
        assert tuple(rev) == (1, "正确", "正确")
    out = {x["id"]: x for x in a.get("/api/exercises").json()}
    assert (
        out[broken[0]]["question"].endswith("得到环庚三烯。")
        and not out[broken[0]]["attempted"]
    )
    assert "answer" not in out[broken[0]] and "example" not in out[broken[0]]
    assert (
        out[broken[1]]["stem_issue"]
        and "answer" not in out[broken[1]]
        and not out[broken[1]]["grade"]
    )
    assert (
        a.post(
            f"/api/exercises/{broken[1]}/attempt", json={"response": "正确"}
        ).status_code
        == 409
    )
    assert (
        b.post(
            f"/api/exercises/{broken[0]}/attempt", json={"response": "正确"}
        ).status_code
        == 404
    )
    done = a.post(
        f"/api/exercises/{broken[0]}/attempt", json={"response": "正确"}
    ).json()
    assert done["grade"] == "正确"
    assert done["example"]["equation"] == "C₆H₆ + CH₂ → C₇H₈"
    assert [s["carbons"] for s in done["example"]["structures"]] == [6, 7]


def test_small_alkane_question_works_without_sources_and_repairs_duplicate_formula(
    clients, monkeypatch
):
    a, _ = clients

    def unavailable(*args, **kwargs):
        pytest.fail("小烷烃题无需模型或扫描件")

    monkeypatch.setattr(tutor.billing, "chat", unavailable)
    prompt = "分子式为 C4H10C4H10 的烷烃有几种同分异构体？写出它们的结构简式，并指出哪种沸点较高。"
    reply = a.post("/api/ask", json={"question": prompt, "mode": "solve"}).json()
    assert reply["status"] == "answered" and not reply["evidence"]
    assert "重复出现" in reply["text"] and "2 种" in reply["text"]
    assert "CH₃–CH₂–CH₂–CH₃" in reply["text"] and "CH₃–CH(CH₃)–CH₃" in reply["text"]
    assert "正丁烷 > 异丁烷" in reply["text"]
    reply = a.post("/api/ask", json={"question": "C₅H₁₂ 烷烃有哪些同分异构体？"}).json()
    assert "3 种" in reply["text"] and "新戊烷" in reply["text"]
    reply = a.post("/api/ask", json={"question": "C6H14 有几种碳骨架异构体？"}).json()
    assert "5 种" in reply["text"] and "2,3-二甲基丁烷" in reply["text"]

    a.put("/api/scope", json={"levels": {"4": "不涉及"}}).raise_for_status()
    assert a.post("/api/ask", json={"question": prompt}).json()["status"] == "scope"


def test_solver_can_use_independent_reasoning_but_not_for_course_specific_questions(
    clients, monkeypatch
):
    a, _ = clients
    seen = []

    def standalone(messages, **kwargs):
        body = json.loads(messages[1]["content"])
        seen.append(body)
        assert not body["materials"]
        return json.dumps(
            {
                "claims": [
                    {"kind": "题干推导", "claim": "可由双键数做判断。", "refs": []}
                ]
            }
        )

    monkeypatch.setattr(tutor.billing, "chat", standalone)
    q = "烯烃的双键怎样影响碳的杂化？"
    first = a.post("/api/ask", json={"question": q}).json()
    assert first["status"] == "answered" and not first["evidence"]
    next_turn = a.post(
        "/api/ask", json={"question": "那为什么呢？", "thread_id": first["thread_id"]}
    ).json()
    assert next_turn["status"] == "answered" and q in seen[-1]["previous_question"]
    assert (
        a.post("/api/ask", json={"question": "老师课件里说的双键是什么？"}).json()[
            "status"
        ]
        == "insufficient"
    )
    assert len(seen) == 2
    a.put("/api/scope", json={"levels": {"1.3": "不涉及"}}).raise_for_status()

    def expands_outside_scope(messages, **kwargs):
        return json.dumps(
            {
                "claims": [
                    {
                        "kind": "通用有机化学",
                        "claim": "这道题需要讨论化学键。",
                        "refs": [],
                    }
                ]
            }
        )

    monkeypatch.setattr(tutor.billing, "chat", expands_outside_scope)
    limited = a.post("/api/ask", json={"question": "解释电子与有机分子的关系。"}).json()
    assert limited["status"] == "scope" and "需要讨论化学键" not in limited["text"]


def test_checked_structure_formulas_have_correct_composition():
    import alkanes
    import equations

    for carbon, all_isomers in alkanes.SKELETONS.items():
        for _, formula in all_isomers:
            assert equations.formula_counts(equations.normalize(formula)) == {
                "C": carbon,
                "H": 2 * carbon + 2,
            }


def test_independent_answer_ignores_unclear_optional_scanned_formula(
    clients, monkeypatch
):
    a, _ = clients
    ready(
        a,
        upload(
            a,
            "这段扫描资料讨论烯烃碳原子的杂化，符号转写不清。",
            ["8.1"],
            "扫描练习.txt",
        ),
    )
    with store.database() as db:
        db.execute("UPDATE m_chunks SET quality='扫描 OCR 转写'")

    def mixed(messages, **kwargs):
        return json.dumps(
            {
                "claims": [
                    {
                        "kind": "题干推导",
                        "claim": "普通烯烃中，参与双键的碳采用 sp² 杂化。",
                        "refs": [],
                    },
                    {
                        "kind": "资料明确记载",
                        "claim": "资料里的例子原样写作 CH3CHCHCH3。",
                        "refs": [{"id": 1, "span": 1}],
                    },
                ]
            }
        )

    monkeypatch.setattr(tutor.billing, "chat", mixed)
    r = a.post("/api/ask", json={"question": "烯烃双键上的碳是什么杂化？"}).json()
    assert r["status"] == "answered" and "sp²" in r["text"]
    assert not r["evidence"] and "OCR" not in r["text"] and "核对" not in r["text"]


COMBUSTION_PARTS = (
    "某烷烃完全燃烧时，生成 CO2 和 H2O 的物质的量之比为 1:1。\n"
    "（1）推测该烷烃的通式应满足什么条件？\n"
    "(2) 写出一个符合条件的烷烃结构简式。"
)


def test_numbered_exercise_includes_negative_conclusion_under_its_own_number(
    clients, monkeypatch
):
    a, _ = clients

    def solve(messages, **kwargs):
        asked = json.loads(messages[1]["content"])["subquestions"]
        assert [p["part"] for p in asked] == [1, 2]
        return json.dumps(
            {
                "claims": [
                    {
                        "kind": "题干推导",
                        "claim": "(2) 不存在符合条件的烷烃结构简式。",
                        "refs": [],
                    },
                    {
                        "part": 1,
                        "kind": "题干推导",
                        "claim": "烷烃的 CO₂ 与 H₂O 的量之比为 n:(n+1)，无正整数可令它为 1:1。",
                        "refs": [],
                    },
                ]
            }
        )

    monkeypatch.setattr(tutor.billing, "chat", solve)
    r = a.post("/api/ask", json={"question": COMBUSTION_PARTS, "mode": "solve"}).json()
    assert r["status"] == "answered"
    assert r["text"].index("（1）") < r["text"].index("（2）")
    assert "（2）\n题干推导｜不存在符合条件的烷烃结构简式" in r["text"]


def test_numbered_exercise_flags_a_skipped_part_and_marks_the_old_reply_for_retry(
    clients, monkeypatch
):
    a, _ = clients

    def misses_second(*args, **kwargs):
        return json.dumps(
            {
                "claims": [
                    {
                        "part": 1,
                        "kind": "题干推导",
                        "claim": "燃烧产物的量之比为 n:(n+1)。",
                        "refs": [],
                    },
                    {
                        "part": 1,
                        "kind": "题干推导",
                        "claim": "对于正整数 n，这个比值小于一。",
                        "refs": [],
                    },
                ]
            }
        )

    monkeypatch.setattr(tutor.billing, "chat", misses_second)
    r = a.post("/api/ask", json={"question": COMBUSTION_PARTS}).json()
    assert r["status"] == "partial"
    assert "（2）这一问还没有可单独确认的答案" in r["text"]
    with store.database() as db:
        db.execute(
            "UPDATE messages SET text=?, status='answered' WHERE tid=? AND role='assistant'",
            ("题干推导｜(1) 此式无解。\n\n题干推导｜不存在对应结构。", r["thread_id"]),
        )
    old = a.get(f"/api/threads/{r['thread_id']}").json()["messages"][-1]
    assert old["missing_numbers"] == [2]


def test_subquestion_markers_handle_circled_unspaced_parts_and_inner_references():
    import subquestions

    assert subquestions.split("已知燃烧结果。①求分子式。②用（1）的结果写结构。") == {
        1: "求分子式。",
        2: "用（1）的结果写结构。",
    }
    assert not subquestions.split("只做第（2）问。（1）求分子式。（2）写结构。")
    assert not subquestions.split("环(2)和环(2)比较。")


REACTION_PARTS = """题目2（有机反应类型判断）
指出下列反应分别属于哪种基本反应类型（填：取代、加成、消去、氧化、酯化）：
(1) 乙烷在光照条件下与氯气反应生成氯乙烷：_________
(2) 乙烯通入溴的四氯化碳溶液中，溶液褪色：_________
(3) 乙醇与浓硫酸共热至170℃生成乙烯：_________
(4) 乙酸与乙醇在浓硫酸催化下加热生成乙酸乙酯：_________
(5) 乙醛在催化加热条件下与氢气反应生成乙醇：_________"""


def test_parent_question_two_does_not_consume_subquestion_one(clients, monkeypatch):
    a, _ = clients
    labels = ["取代", "加成", "消去", "酯化", "加成"]

    def solve(messages, **kwargs):
        parts = json.loads(messages[1]["content"])["subquestions"]
        assert [part["part"] for part in parts] == [1, 2, 3, 4, 5]
        assert parts[0]["text"].startswith("乙烷在光照")
        assert parts[1]["text"].startswith("乙烯通入溴")
        return json.dumps(
            {
                "claims": [
                    {
                        "kind": "题干推导",
                        "claim": f"({n}) {labels[n - 1]}：分类依据。",
                        "refs": [],
                    }
                    for n in (2, 3, 4, 5, 1)
                ]
            }
        )

    monkeypatch.setattr(tutor.billing, "chat", solve)
    result = a.post(
        "/api/ask", json={"question": REACTION_PARTS, "mode": "solve"}
    ).json()
    assert result["status"] == "answered"
    assert re.findall(r"(?m)^（(\d)）\n题干推导｜(\w+)：", result["text"]) == list(
        zip("12345", labels)
    )
    assert "补充说明" not in result["text"]

    legacy = (
        "（2）\n题干推导｜加成：乙烯双键发生加成。\n\n（3）\n题干推导｜消去。\n\n"
        "（4）\n题干推导｜酯化。\n\n（5）\n题干推导｜加成。\n\n"
        "补充说明\n题干推导｜(1) 取代（自由基取代）：氯替代一个氢。\n\n题目的五个备选类型可重复使用。"
    )
    with store.database() as db:
        db.execute(
            "UPDATE messages SET text=? WHERE tid=? AND role='assistant'",
            (legacy, result["thread_id"]),
        )
    history = a.get(f"/api/threads/{result['thread_id']}").json()
    restored = history["messages"][-1]["text"]
    assert restored.startswith("（1）\n题干推导｜取代（自由基取代）")
    assert re.findall(r"(?m)^（(\d)）$", restored) == list("12345")
    assert restored.endswith("补充说明\n题目的五个备选类型可重复使用。")
    with store.database() as db:
        assert (
            db.execute(
                "SELECT text FROM messages WHERE tid=? AND role='assistant'",
                (result["thread_id"],),
            ).fetchone()["text"]
            == legacy
        )


def test_screenshot_question_titles_keep_option_explanations_in_their_own_parts(
    clients, monkeypatch
):
    a, _ = clients
    extracted = (
        "題目１（同系物与同分异构体）\nA. 分子式相同而结构不同\nB. 通式相同\n"
        "第 2 题（有机反应类型）\nA. 取代反应\nD. 燃烧一定要加高锰酸钾"
    )
    monkeypatch.setattr(
        server.question_files, "extract", lambda *args: (extracted, True, "")
    )

    def solve(messages, **kwargs):
        request = json.loads(messages[1]["content"])
        assert [(p["part"], p["text"][:2]) for p in request["subquestions"]] == [
            (1, "（同"),
            (2, "（有"),
        ]
        return json.dumps(
            {
                "claims": [
                    {
                        "part": 2,
                        "kind": "题干推导",
                        "claim": "答案：D\nA 正确：这是**取代反应**。\nD 错误：燃烧由氧气提供氧化作用。",
                        "refs": [],
                    },
                    {
                        "part": 1,
                        "kind": "题干推导",
                        "claim": "答案：A\nA 正确：**分子式相同，结构不同**。\nB 错误：还要结构相似。",
                        "refs": [],
                    },
                ]
            }
        )

    monkeypatch.setattr(tutor.billing, "chat", solve)
    upload = a.post(
        "/api/question-attachments", files={"file": ("粘贴图片.png", b"png")}
    )
    assert upload.status_code == 200
    answer = a.post(
        "/api/ask",
        json={
            "question": "解答图中两道题",
            "mode": "solve",
            "attachment_ids": [upload.json()["id"]],
        },
    ).json()
    assert answer["status"] == "answered"
    first, second = answer["text"].split("题目 2\n")
    assert "题目 1\n题干推导｜答案：A" in first
    assert "答案：D" in second
    assert "**分子式相同，结构不同**" in first and "**取代反应**" in second


def test_answer_emphasis_cannot_obscure_an_excluded_term():
    answer = tutor.verified_answer(
        json.dumps(
            {
                "claims": [
                    {
                        "kind": "题干推导",
                        "claim": "这是羧**酸**的性质。",
                        "refs": [],
                    }
                ]
            }
        ),
        "说明该物质的性质。",
        [],
        independent=True,
        scope_terms=("羧酸",),
    )
    assert answer["status"] == "scope"


def test_unified_question_entry_orders_numbered_parts_across_attachments(
    clients, monkeypatch
):
    a, _ = clients
    states = {
        "后半页.png": "题目2（结构式判断）\n分子式为CaH。的链状有机物能使溴溶液褪色，存在顺反异构。\n"
        "（1）画出顺式结构式和反式结构式。\n（2）与酸性高锰酸钾反应的现象和产物是什么？\n"
        "题目3（计算）\n（1）求该烃的相对分子质量。\n（2）写出该烃的结构简式。",
        "第一页.png": "题目1（选择题）\n下列有关同系物的说法，正确的是哪一项？\nA. 沸点一定相同\nB. 结构相似",
    }
    monkeypatch.setattr(
        server.question_files, "extract", lambda name, *_: (states[name], True, "")
    )
    calls = []

    def solve(messages, **kwargs):
        payload = json.loads(messages[1]["content"])
        calls.append((messages, kwargs))
        assert "先用一行给出直接答案" in messages[0]["content"]
        assert [entry["part"] for entry in payload["subquestions"]] == [1, "3.1", "3.2"]
        return json.dumps(
            {
                "claims": [
                    {
                        "kind": "题干推导",
                        "claim": "题目3（2）**CH₂=CH₂**。",
                        "refs": [],
                    },
                    {
                        "part": 3,
                        "kind": "题干推导",
                        "claim": "题目 3 (1) **28**。",
                        "refs": [],
                    },
                    {
                        "kind": "题干推导",
                        "claim": "题目1答案：B。A错误：沸点可不同。B正确：结构相似。",
                        "refs": [],
                    },
                ]
            }
        )

    monkeypatch.setattr(tutor.billing, "chat", solve)
    uploads = [
        a.post("/api/question-attachments", files={"file": (name, b"png")}).json()["id"]
        for name in states
    ]
    for legacy in ({}, {"mode": "ask"}, {"mode": "solve"}):
        response = a.post("/api/ask", json={"attachment_ids": uploads, **legacy}).json()
        assert response["status"] == "answered"
        assert re.findall(r"(?m)^题目 .+$", response["text"]) == [
            "题目 1",
            "题目 2（1）",
            "题目 2（2）",
            "题目 3（1）",
            "题目 3（2）",
        ]
        assert [row["part"] for row in response["examples"]] == ["2.1"]
        assert "2 mol 乙酸" in response["text"]
    assert calls[0] == calls[1] == calls[2]

    old = "\n\n".join(
        (
            "题干推导｜题目1答案：B。A错误：可有不同沸点。B正确：结构相似。",
            "题干推导｜题目2第一步：分子式没有辨清。",
            r"题干推导｜题目2（1）顺式（SMILES：C/C=C\C），反式（SMILES：C/C=C/C）。",
            "题干推导｜题目2（2）先得到乙醛，随后乙酸。",
            "题干推导｜题目3 (1) 相对分子质量为28。",
            "题干推导｜题目3（2）结构简式 CH2=CH2。",
        )
    )
    with store.database() as db:
        db.execute(
            "UPDATE messages SET text=?,examples='[]' WHERE tid=? AND role='assistant'",
            (old, response["thread_id"]),
        )
    restored = a.get(f"/api/threads/{response['thread_id']}").json()["messages"][-1]
    assert restored["missing_numbers"] == []
    assert "题目 1\n题干推导｜答案：B。" in restored["text"]
    assert "2 mol 乙酸" in restored["text"] and "乙醛" not in restored["text"]
    assert restored["examples"][0]["part"] == "2.1"


def test_attachment_nested_butene_questions_show_two_stereo_drawings(
    clients, monkeypatch
):
    a, _ = clients
    extracted = (
        "题目1（同系物）\n选择正确项。\nA. 甲项\nB. 乙项\n"
        "题目2（画图与结构式判断）\n题目：\n"
        "分子式为C4H。的某链状有机物，能使溴的四氯化碳溶液褪色，且存在顺反异构现象。\n"
        "（1）请画出该有机物的顺式结构式和反式结构式（写出结构简式或画出碳骨架）。\n"
        "（2）若与酸性高锰酸钾溶液反应，现象是什么？产物是什么？"
    )
    monkeypatch.setattr(
        server.question_files, "extract", lambda *args: (extracted, True, "")
    )

    def solve(messages, **kwargs):
        request = json.loads(messages[1]["content"])
        assert [part["part"] for part in request["subquestions"]] == [1]
        return json.dumps(
            {
                "claims": [
                    {"part": 1, "kind": "题干推导", "claim": "答案：B", "refs": []}
                ]
            }
        )

    monkeypatch.setattr(tutor.billing, "chat", solve)
    attachment = a.post(
        "/api/question-attachments", files={"file": ("题目.png", b"png")}
    )
    assert attachment.is_success
    response = a.post(
        "/api/ask",
        json={
            "question": "请解答附件中的题目。",
            "mode": "solve",
            "attachment_ids": [attachment.json()["id"]],
        },
    ).json()
    assert response["status"] == "answered"
    assert re.findall(r"(?m)^题目 .+$", response["text"]) == [
        "题目 1",
        "题目 2（1）",
        "题目 2（2）",
    ]
    assert "2 mol 乙酸" in response["text"].split("题目 2（2）")[1]
    nested = [item for item in response["examples"] if item["part"] == "2.1"]
    assert len(nested) == 1
    diagram = nested[0]["example"]
    assert diagram["answer_diagram"]
    assert [s["label"][0] for s in diagram["structures"]] == ["顺", "反"]
    images = []
    for structure in diagram["structures"]:
        img = a.get("/api/structure.png", params={"smiles": structure["smiles"]})
        assert img.is_success and img.content.startswith(b"\x89PNG\r\n\x1a\n")
        images.append(img.content)
    assert images[0] != images[1]

    old = (
        "题目 1\n题干推导｜答案：B\n\n题目 2\n题干推导｜该化合物是 2-丁烯。\n\n"
        "题干推导｜紫色褪去，得到乙酸。\n\n补充说明\n"
        "题干推导｜（1）顺式：两个甲基在同侧（SMILES：C/C=C\\C）；反式（SMILES：C/C=C/C）。"
    )
    with store.database() as db:
        db.execute(
            "UPDATE messages SET text=?,examples='[]' WHERE tid=? AND role='assistant'",
            (old, response["thread_id"]),
        )
    restored = a.get(f"/api/threads/{response['thread_id']}").json()["messages"][-1]
    assert restored["text"] == response["text"]
    assert restored["examples"] == response["examples"]
    with store.database() as db:
        assert (
            db.execute(
                "SELECT text FROM messages WHERE tid=? AND role='assistant'",
                (response["thread_id"],),
            ).fetchone()["text"]
            == old
        )


def test_numbered_drawings_require_stereochemistry_and_keep_the_right_part():
    import structures
    import subquestions

    assert structures.drawings_requested("此问不用画出顺反结构式。") == 0
    assert structures.drawings_requested("画出结构简式，不考虑顺反异构。") == 1
    assert structures.drawings_requested("请画出顺式结构式与反式结构式。") == 2
    prompt = "题目 2\n（1）画出顺反结构式。\n（2）说明两者的区别。"
    parts = subquestions.split(prompt)
    claims = [
        {"part": 2, "kind": "题干推导", "claim": "比较甲基的位置。", "refs": []},
        {
            "part": 1,
            "kind": "题干推导",
            "claim": "顺式（SMILES：C/C=C\\C）；反式（SMILES：C/C=C/C）。",
            "refs": [],
        },
    ]
    result = tutor.verified_answer(
        json.dumps({"claims": claims}),
        prompt,
        [],
        independent=True,
        parts=parts,
        drawings={1: 2},
    )
    assert result["status"] == "answered"
    assert [
        (x["part"], [s["label"] for s in x["example"]["structures"]])
        for x in result["examples"]
    ] == [(1, ["Z 构型", "E 构型"])]
    claims[1]["claim"] = "两个结构（SMILES：CC=CC）；（SMILES：C/C=C/C）。"
    incomplete = tutor.verified_answer(
        json.dumps({"claims": claims}),
        prompt,
        [],
        independent=True,
        parts=parts,
        drawings={1: 2},
    )
    assert incomplete["status"] == "partial"
    assert not incomplete.get("examples")


def test_exercise_note_keeps_structured_review_and_upgrades_a_legacy_plain_copy(
    clients, monkeypatch
):
    a, b = clients
    rule = "吡啶环 C2、C4 或 C6 位的侧链可在强碱催化下缩合，C3 位侧链在相同条件下难发生反应。"
    ready(a, upload(a, rule, ["19.8"], "吡啶侧链.txt"))
    item = {
        "question": "吡啶 C3 位侧链的 α-H 与 C2 位侧链在相同条件下都能发生缩合。",
        "options": ["正确", "错误"],
        "answer": "错误",
        "steps": "比较环上的取代位置。",
        "pitfall": "比较相同条件。",
    }
    monkeypatch.setattr(tutor.billing, "chat", lambda *args, **kwargs: json.dumps(item))
    question = a.post(
        "/api/exercises", json={"chapter_id": "19.8", "type": "判断题"}
    ).json()
    url = f"/api/exercises/{question['id']}"
    resolved = a.post(url + "/attempt", json={"response": "正确"}).json()
    assert resolved["grade"] == "错误"
    molecules = resolved["example"]["structures"]
    assert len(molecules) == 2 and molecules[0]["smiles"] != molecules[1]["smiles"]
    for structure in molecules:
        image = a.get("/api/structure.png", params={"smiles": structure["smiles"]})
        assert image.is_success and image.content.startswith(b"\x89PNG\r\n\x1a\n")
    assert a.get("/api/structure.png", params={"smiles": "C1"}).status_code == 422
    assert a.get("/api/structure.png", params={"smiles": "C.C"}).status_code == 422
    fresh = a.post(
        "/api/notes", json={"source": {"exercise_id": question["id"]}}
    ).json()
    assert fresh["blocks"] == []
    assert fresh["source"]["review"]["response"] == "正确"
    assert fresh["source"]["review"]["example"] == resolved["example"]
    assert a.post(url + "/attempt", json={"response": "错误"}).json()["grade"] == "正确"
    replica = a.post("/api/notes", json={"source": {"note_id": fresh["id"]}}).json()
    assert replica["source"]["review"]["grade"] == "错误"
    assert (
        b.post("/api/notes", json={"source": {"note_id": fresh["id"]}}).status_code
        == 404
    )
    legacy = dict(replica["source"])
    legacy.pop("review")
    with store.database() as db:
        db.execute(
            "UPDATE notes SET source=?,blocks=? WHERE id=?",
            (
                json.dumps(legacy),
                json.dumps(
                    [
                        {
                            "type": "paragraph",
                            "text": legacy["text"],
                            "runs": [{"text": legacy["text"]}],
                        }
                    ]
                ),
                replica["id"],
            ),
        )
    opened = next(n for n in a.get("/api/notes").json() if n["id"] == replica["id"])
    assert (
        opened["blocks"] == []
        and opened["source"]["review"]["example"] == resolved["example"]
    )
    assert opened["source"]["review"]["grade"] == ""
    personal = [{"type": "paragraph", "text": "我需要再对照 C4 位。"}]
    changed = a.patch(
        f"/api/notes/{opened['id']}",
        json={"revision": opened["revision"], "blocks": personal},
    ).json()
    assert changed["blocks"] == personal


def test_chat_examples_survive_history_and_capture(clients, monkeypatch):
    a, _ = clients
    example = {
        "setup": "比较官能团。",
        "structures": [
            {"label": "乙醇", "smiles": "CCO", "formula": "C2H6O"},
            {"label": "二甲醚", "smiles": "COC", "formula": "C2H6O"},
        ],
        "reason": "比较 **羟基** 与醚键。",
    }
    monkeypatch.setattr(
        tutor.billing,
        "chat",
        lambda *args, **kwargs: json.dumps(
            {
                "claims": [
                    {
                        "kind": "题干推导",
                        "claim": "它们是官能团异构体。",
                        "refs": [],
                        "example": example,
                    }
                ]
            }
        ),
    )
    data = a.post("/api/ask", json={"question": "举例讲解官能团异构"}).json()
    assert data["status"] == "answered"
    assert data["examples"][0]["example"]["structures"][0]["smiles"] == "CCO"
    tid = data["thread_id"]
    assert (
        a.get(f"/api/threads/{tid}").json()["messages"][-1]["examples"]
        == data["examples"]
    )
    note = a.post(
        "/api/notes", json={"source": {"thread_id": tid, "message_index": 1}}
    ).json()
    assert note["source"]["examples"] == data["examples"]


def test_choice_answer_note_has_a_topic_title_and_complete_question(
    clients, monkeypatch
):
    a, _ = clients
    question = (
        "题目1（结构性质与反应）\n下列关于有机物的说法中，正确的是（ ）\n"
        "A. 苯含三个可独立加成的碳碳双键。\n"
        "B. 丁醇和乙酸的酸性相同。\n"
        "C. 乙烯使溴水和酸性高锰酸钾褪色的原理一样。\n"
        "D. 油脂在碱性条件下水解可用于制肥皂。"
    )
    simple_answer = "答案：D\nD 正确：油脂的碱性水解称为皂化反应。"
    monkeypatch.setattr(
        tutor.billing,
        "chat",
        lambda *args, **kwargs: json.dumps(
            {"claims": [{"kind": "题干推导", "claim": simple_answer, "refs": []}]}
        ),
    )
    turn = a.post("/api/ask", json={"question": question, "mode": "solve"}).json()
    source = {"thread_id": turn["thread_id"], "message_index": 1}
    saved = a.post("/api/notes", json={"source": source}).json()
    assert saved["title"] == "结构性质与反应"
    assert (
        saved["source"]["question"] == question
        and simple_answer in saved["source"]["text"]
    )
    custom = a.post(
        "/api/notes", json={"source": source, "title": "我的皂化复习"}
    ).json()
    assert custom["title"] == "我的皂化复习"
    blocks = [{"type": "paragraph", "text": "复习时注意二者机理不同。"}]
    legacy = {k: v for k, v in saved["source"].items() if not k.startswith("question")}
    with store.database() as db:
        db.execute(
            "UPDATE notes SET title=?,source=?,blocks=? WHERE id=?",
            (question[:100], json.dumps(legacy), json.dumps(blocks), saved["id"]),
        )
    notes = {n["id"]: n for n in a.get("/api/notes").json()}
    restored = notes[saved["id"]]
    assert restored["title"] == "结构性质与反应"
    assert restored["source"]["question"] == question
    assert restored["blocks"] == blocks
    assert notes[custom["id"]]["title"] == "我的皂化复习"
