from flask import Flask, render_template_string, request, jsonify, redirect, url_for, session, Response, abort
import base64
import hashlib
import json
import os
import time
from datetime import timedelta
from urllib.parse import urlparse, unquote
import requests

app = Flask(__name__)

# ==========================================
# 설정값 (Render 환경 변수에서 읽어옴)
# ==========================================
BARK_KEY = os.environ.get("BARK_KEY", "")
ADMIN_PIN = os.environ.get("ADMIN_PIN", "0907")
app.secret_key = os.environ.get("SECRET_KEY", "change-me-please")
# 관리자 로그인 유지 기간 (브라우저를 닫거나 오래 둬도 30일간 유지)
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(days=30)

# 메뉴를 영구 저장할 DB 주소 (Neon). 없으면 menu.json 파일에 저장(임시, 재시작 시 초기화)
DATABASE_URL = os.environ.get("DATABASE_URL", "")
MENU_FILE = 'menu.json'
app.config['MAX_FORM_MEMORY_SIZE'] = 5_000_000

ALLOWED_IMG_PREFIXES = (
    "data:image/jpeg;base64,",
    "data:image/png;base64,",
    "data:image/webp;base64,",
)


def db_connect():
    import pg8000.native
    u = urlparse(DATABASE_URL)
    return pg8000.native.Connection(
        user=unquote(u.username or ""),
        password=unquote(u.password or ""),
        host=u.hostname,
        port=u.port or 5432,
        database=(u.path or "/").lstrip("/"),
        ssl_context=True,
        timeout=15,
    )


def db_run(fn):
    """DB 연결 후 fn(conn) 실행. 잠든 DB가 깨어나는 시간을 고려해 최대 3번 재시도."""
    last = None
    for _ in range(3):
        try:
            conn = db_connect()
            try:
                conn.run("CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
                return fn(conn)
            finally:
                conn.close()
        except Exception as e:
            last = e
            print("DB 오류, 재시도:", e)
            time.sleep(1.5)
    raise last


def db_get(key):
    rows = db_run(lambda c: c.run("SELECT v FROM kv WHERE k = :k", k=key))
    return rows[0][0] if rows else None


def db_set(key, value):
    db_run(lambda c: c.run(
        "INSERT INTO kv (k, v) VALUES (:k, :v) ON CONFLICT (k) DO UPDATE SET v = EXCLUDED.v",
        k=key, v=value))


def thumb_url(m):
    img = m.get("img", "")
    if img.startswith("data:image/"):
        return f"/img/{m['id']}?v={hashlib.md5(img.encode()).hexdigest()[:8]}"
    return ""


def load_menu():
    if DATABASE_URL:
        raw = db_get("menu")
        if raw is not None:
            return json.loads(raw)
    elif os.path.exists(MENU_FILE):
        try:
            with open(MENU_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
            if data:
                return data
        except Exception:
            pass
    return [
        {"id": 1, "name": "나래 하이볼", "subtitle": "깔끔하고 시원한 위스키 하이볼", "description": "산토리 위스키 45ml, 탄산수 120ml", "img": ""},
        {"id": 2, "name": "어쿠스틱 드링크", "subtitle": "달콤하고 부드러운 과일 칵테일", "description": "보드카 30ml, 크랜베리 주스 60ml", "img": ""},
    ]


def save_menu(menu):
    if DATABASE_URL:
        db_set("menu", json.dumps(menu, ensure_ascii=False))
        return
    with open(MENU_FILE, 'w', encoding='utf-8') as f:
        json.dump(menu, f, ensure_ascii=False, indent=2)


def send_bark(title, body):
    """Bark로 아이폰에 푸시 알림 전송. 성공 여부를 반환."""
    if not BARK_KEY:
        print("BARK_KEY 환경 변수가 없습니다.")
        return False
    try:
        r = requests.post(
            "https://api.day.app/push",
            json={
                "device_key": BARK_KEY,
                "title": title,
                "body": body,
                "group": "calli-bar",
                "sound": "bell",
                "level": "timeSensitive",
            },
            timeout=10,
        )
        print("Bark 응답:", r.status_code, r.text[:200])
        return r.status_code == 200
    except Exception as e:
        print("Bark 전송 실패:", e)
        return False


# ==========================================
# 라우팅
# ==========================================
@app.route('/')
def index():
    menu = load_menu()
    # 손님에게는 레시피(description)를 숨김
    public_menu = [{"id": m["id"], "name": m["name"], "subtitle": m.get("subtitle", ""), "img": thumb_url(m)} for m in menu]
    return render_template_string(INDEX_HTML, menu_json=json.dumps(public_menu, ensure_ascii=False))


@app.route('/order', methods=['POST'])
def order():
    data = request.get_json(silent=True) or {}
    menu = load_menu()

    lines = []
    total = 0
    for item in data.get('items', []):
        original = next((m for m in menu if m['id'] == item.get('id')), None)
        if not original:
            continue
        try:
            qty = int(item.get('qty', 0))
        except (TypeError, ValueError):
            continue
        if qty <= 0:
            continue
        total += qty
        recipe = original.get('description') or '레시피 없음'
        lines.append(f"▪ {original['name']} x {qty}\n  {recipe}")

    if not lines:
        return jsonify({"status": "empty"}), 400

    body = "\n\n".join(lines)
    send_bark(f"새 주문! 총 {total}잔", body)
    return jsonify({"status": "success"})


@app.route('/login', methods=['POST'])
def login():
    if request.form.get('pin') == ADMIN_PIN:
        session.permanent = True
        session['admin'] = True
        return redirect(url_for('admin'))
    return "<script>alert('핀번호 오류'); history.back();</script>"


@app.route('/ping')
def ping():
    # 관리자 화면이 열려 있는 동안 서버가 잠들지 않게 주기적으로 호출됨 (DB는 건드리지 않음)
    return "ok"


@app.route('/logout')
def logout():
    session.pop('admin', None)
    return redirect(url_for('index'))


@app.route('/bark-test')
def bark_test():
    if not session.get('admin'):
        return redirect(url_for('index'))
    ok = send_bark("테스트 알림", "Bark 연결 성공! 주문이 들어오면 이렇게 와요.")
    msg = "알림을 보냈어요. 폰을 확인해 보세요." if ok else "전송 실패. BARK_KEY 환경 변수를 확인하세요."
    return f"<script>alert('{msg}'); location.href='/admin';</script>"


@app.route('/admin', methods=['GET', 'POST'])
def admin():
    if not session.get('admin'):
        return redirect(url_for('index'))

    menu = load_menu()

    if request.method == 'POST':
        action = request.form.get('action')

        if action == 'add':
            name = request.form.get('name')
            subtitle = request.form.get('subtitle')
            description = request.form.get('description')

            # 사진은 브라우저에서 작게 줄인 뒤 글자 데이터(base64)로 넘어옴
            img_data = request.form.get('img_data', '')
            if not (img_data.startswith(ALLOWED_IMG_PREFIXES) and len(img_data) < 1_500_000):
                img_data = ""

            new_id = max([m['id'] for m in menu], default=0) + 1
            menu.append({"id": new_id, "name": name, "subtitle": subtitle, "description": description, "img": img_data})

        elif action == 'edit':
            item_id = int(request.form.get('id'))
            target = next((m for m in menu if m['id'] == item_id), None)
            if target:
                target['name'] = request.form.get('name') or target['name']
                target['subtitle'] = request.form.get('subtitle', '')
                target['description'] = request.form.get('description', '')
                img_data = request.form.get('img_data', '')
                if img_data.startswith(ALLOWED_IMG_PREFIXES) and len(img_data) < 1_500_000:
                    target['img'] = img_data          # 새 사진으로 교체
                elif request.form.get('remove_img') == '1':
                    target['img'] = ""                # 사진 삭제
                # 아무것도 안 건드리면 기존 사진 유지

        elif action == 'delete':
            item_id = int(request.form.get('id'))
            menu = [m for m in menu if m['id'] != item_id]

        elif action == 'move_up':
            item_id = int(request.form.get('id'))
            idx = next(i for i, m in enumerate(menu) if m['id'] == item_id)
            if idx > 0:
                menu[idx], menu[idx - 1] = menu[idx - 1], menu[idx]

        elif action == 'move_down':
            item_id = int(request.form.get('id'))
            idx = next(i for i, m in enumerate(menu) if m['id'] == item_id)
            if idx < len(menu) - 1:
                menu[idx], menu[idx + 1] = menu[idx + 1], menu[idx]

        save_menu(menu)
        if action in ('add', 'edit'):
            # saved=1 은 "저장 성공"을 브라우저에 알려서 임시저장본을 지우게 함
            return redirect(url_for('admin', saved=1))
        return redirect(url_for('admin'))

    view = [dict(m, thumb=thumb_url(m)) for m in menu]
    # 수정 창에 채워 넣을 가벼운 데이터 (사진 원본은 제외)
    items = [{"id": m["id"], "name": m.get("name", ""), "subtitle": m.get("subtitle", ""),
              "description": m.get("description", ""), "thumb": m["thumb"]} for m in view]
    return render_template_string(ADMIN_HTML, menu=view, items=items)


@app.route('/img/<int:item_id>')
def item_image(item_id):
    menu = load_menu()
    m = next((x for x in menu if x['id'] == item_id), None)
    data = (m or {}).get('img', '')
    if not data.startswith(ALLOWED_IMG_PREFIXES):
        abort(404)
    header, b64 = data.split(',', 1)
    mime = header[5:].split(';')[0]
    resp = Response(base64.b64decode(b64), mimetype=mime)
    resp.headers['Cache-Control'] = 'public, max-age=86400'
    return resp


# ==========================================
# 메인 화면 HTML
# ==========================================
INDEX_HTML = """
<!DOCTYPE html>
<html lang="ko">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
    <title>Calli's Bar</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
        body { font-family: -apple-system, sans-serif; background-color: #3a4a4a; display: flex; justify-content: center; min-height: 100vh; }
        .mobile-container { width: 100%; max-width: 480px; background: #e2e8e8; min-height: 100vh; position: relative; padding-bottom: 100px; }
        .admin-btn { position: absolute; top: 15px; right: 15px; font-size: 0.7rem; color: #999; cursor: pointer; text-decoration: underline; z-index: 10; }
        .header { text-align: center; padding: 40px 20px; }
        .logo { width: 80px; height: 80px; background: #8bc34a; border-radius: 50%; margin: 0 auto 15px; display: flex; justify-content: center; align-items: center; font-size: 40px; }
        .header h1 { font-size: 1.5rem; color: #333; font-weight: 800; }
        .menu-list { padding: 0 20px; display: flex; flex-direction: column; gap: 15px; }
        .menu-item { background: white; border-radius: 12px; padding: 15px; display: flex; align-items: center; box-shadow: 0 2px 8px rgba(0,0,0,0.05); }
        .menu-img { width: 60px; height: 60px; border-radius: 8px; object-fit: cover; background: #eee; margin-right: 15px; flex-shrink: 0; }
        .menu-info { flex: 1; min-width: 0; }
        .menu-name { font-size: 1rem; font-weight: 600; color: #333; }
        .menu-subtitle { font-size: 0.75rem; color: #888; margin-top: 2px; }
        .qty-control { display: flex; align-items: center; gap: 10px; background: #f5f5f5; border-radius: 20px; padding: 5px; }
        .qty-btn { width: 30px; height: 30px; border-radius: 50%; border: none; background: white; font-size: 1.2rem; font-weight: bold; color: #333; display: flex; justify-content: center; align-items: center; box-shadow: 0 1px 3px rgba(0,0,0,0.1); cursor: pointer; }
        .qty-num { width: 20px; text-align: center; font-weight: bold; font-size: 1rem; }
        .bottom-bar { position: fixed; bottom: 0; width: 100%; max-width: 480px; background: white; padding: 15px 20px; box-shadow: 0 -2px 10px rgba(0,0,0,0.05); display: flex; justify-content: center; z-index: 100; }
        .order-btn { width: 100%; padding: 18px; border-radius: 12px; border: none; font-size: 1.1rem; font-weight: bold; color: white; background: #ccc; transition: background 0.3s; cursor: not-allowed; }
        .order-btn.active { background: #e94560; cursor: pointer; box-shadow: 0 4px 15px rgba(233, 69, 96, 0.3); }
        .modal-overlay { display: none; position: fixed; top: 0; left: 0; width: 100%; height: 100%; background: rgba(0,0,0,0.7); z-index: 1000; justify-content: center; align-items: center; }
        .modal-box { background: white; padding: 30px; border-radius: 15px; text-align: center; width: 300px; }
        .pin-input { width: 100%; padding: 15px; font-size: 1.5rem; text-align: center; letter-spacing: 10px; border: 2px solid #ddd; border-radius: 10px; margin-bottom: 20px; }
        .modal-btns { display: flex; gap: 10px; }
        .modal-btn { flex: 1; padding: 12px; border-radius: 8px; border: none; font-weight: bold; cursor: pointer; }
        .btn-cancel { background: #eee; color: #555; }
        .btn-confirm { background: #e94560; color: white; }
    </style>
</head>
<body>

<div class="mobile-container">
    <div class="admin-btn" onclick="openAdminModal()">관리자모드</div>
    <div class="header">
        <div class="logo">🍸</div>
        <h1>Calli's Bar</h1>
    </div>
    <div class="menu-list" id="menuList"></div>
    <div class="bottom-bar">
        <button class="order-btn" id="orderBtn" onclick="submitOrder()" disabled>주문하기 (0개)</button>
    </div>
</div>

<div class="modal-overlay" id="adminModal">
    <div class="modal-box">
        <h2>🔒 관리자 인증</h2>
        <input type="password" id="pinInput" class="pin-input" maxlength="4" inputmode="numeric" placeholder="****">
        <div class="modal-btns">
            <button class="modal-btn btn-cancel" onclick="closeAdminModal()">취소</button>
            <button class="modal-btn btn-confirm" onclick="checkPin()">확인</button>
        </div>
    </div>
</div>

<form id="loginForm" action="/login" method="POST" style="display:none;">
    <input type="hidden" name="pin" id="hiddenPin">
</form>

<script>
    const menuData = {{ menu_json | safe }};
    let cart = {};
    let totalItems = 0;

    function esc(s) {
        return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
    }

    function renderMenu() {
        const list = document.getElementById('menuList');
        list.innerHTML = '';
        menuData.forEach(item => {
            const qty = cart[item.id] || 0;
            const imgSrc = item.img ? item.img : 'https://via.placeholder.com/60?text=No+Image';
            const div = document.createElement('div');
            div.className = 'menu-item';
            div.innerHTML = `
                <img src="${esc(imgSrc)}" class="menu-img">
                <div class="menu-info">
                    <div class="menu-name">${esc(item.name)}</div>
                    <div class="menu-subtitle">${esc(item.subtitle)}</div>
                </div>
                <div class="qty-control">
                    <button class="qty-btn" onclick="changeQty(${item.id}, -1)">-</button>
                    <div class="qty-num" id="qty-${item.id}">${qty}</div>
                    <button class="qty-btn" onclick="changeQty(${item.id}, 1)">+</button>
                </div>
            `;
            list.appendChild(div);
        });
    }

    function changeQty(id, delta) {
        if (!cart[id]) cart[id] = 0;
        cart[id] += delta;
        if (cart[id] < 0) cart[id] = 0;
        document.getElementById(`qty-${id}`).innerText = cart[id];
        updateOrderButton();
    }

    function updateOrderButton() {
        totalItems = Object.values(cart).reduce((a, b) => a + b, 0);
        const btn = document.getElementById('orderBtn');
        btn.innerText = `주문하기 (${totalItems}개)`;
        if (totalItems > 0) {
            btn.classList.add('active');
            btn.disabled = false;
        } else {
            btn.classList.remove('active');
            btn.disabled = true;
        }
    }

    function submitOrder() {
        if (totalItems === 0) return;
        const btn = document.getElementById('orderBtn');
        btn.disabled = true;
        const orderItems = menuData.filter(item => cart[item.id] > 0).map(item => ({
            id: item.id, qty: cart[item.id]
        }));

        fetch('/order', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ items: orderItems })
        })
        .then(res => res.json())
        .then(data => {
            alert("✅ 주문이 완료되었습니다!\\n잠시만 기다려주세요.");
            cart = {};
            renderMenu();
            updateOrderButton();
        })
        .catch(err => { alert("❌ 오류가 발생했습니다."); updateOrderButton(); });
    }

    function openAdminModal() {
        document.getElementById('adminModal').style.display = 'flex';
        document.getElementById('pinInput').value = '';
        document.getElementById('pinInput').focus();
    }
    function closeAdminModal() { document.getElementById('adminModal').style.display = 'none'; }
    function checkPin() {
        const pin = document.getElementById('pinInput').value;
        if (pin.length !== 4) { alert("4자리 핀번호를 입력해주세요."); return; }
        document.getElementById('hiddenPin').value = pin;
        document.getElementById('loginForm').submit();
    }

    renderMenu();
    updateOrderButton();
</script>
</body>
</html>
"""

# ==========================================
# 관리자 화면 HTML
# ==========================================
ADMIN_HTML = """
<!DOCTYPE html>
<html lang="ko">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>메뉴 관리자</title>
    <style>
        body { font-family: sans-serif; background: #f0f0f0; padding: 20px; }
        .container { max-width: 600px; margin: 0 auto; background: white; padding: 20px; border-radius: 10px; box-shadow: 0 2px 10px rgba(0,0,0,0.1); }
        h1 { margin-bottom: 20px; font-size: 1.5rem; }
        .top-links { float: right; font-size: 0.8rem; }
        .top-links a { margin-left: 10px; color: #dc3545; text-decoration: underline; }
        .top-links a.test { color: #007bff; }
        .fab { position: fixed; bottom: 30px; right: 30px; width: 60px; height: 60px; border-radius: 50%; background: #007bff; color: white; font-size: 2rem; border: none; box-shadow: 0 4px 15px rgba(0,123,255,0.4); cursor: pointer; display: flex; justify-content: center; align-items: center; }
        ul { list-style: none; padding: 0; }
        li { display: flex; justify-content: space-between; align-items: center; padding: 15px 0; border-bottom: 1px solid #eee; gap: 10px; }
        .item-info { flex: 1; min-width: 0; }
        .item-name { font-weight: bold; font-size: 1rem; }
        .item-subtitle { font-size: 0.8rem; color: #666; }
        .item-recipe { font-size: 0.75rem; color: #aaa; font-style: italic; }
        .actions { display: flex; gap: 5px; }
        button { padding: 8px 12px; border: none; border-radius: 5px; cursor: pointer; font-weight: bold; }
        .delete { background: #dc3545; color: white; }
        .move { background: #6c757d; color: white; font-size: 1rem; }
        .edit { background: #28a745; color: white; }
        .modal { display: none; position: fixed; top: 0; left: 0; width: 100%; height: 100%; background: rgba(0,0,0,0.5); justify-content: center; align-items: center; z-index: 1000; }
        .modal-content { background: white; padding: 25px; border-radius: 10px; width: 90%; max-width: 400px; }
        .modal-content h2 { margin-bottom: 15px; font-size: 1.2rem; }
        .modal-content input, .modal-content textarea { width: 100%; padding: 10px; margin-bottom: 10px; border: 1px solid #ddd; border-radius: 5px; box-sizing: border-box; font-size: 16px; }
        .modal-content textarea { height: 80px; resize: none; }
        .file-upload-wrapper { border: 2px dashed #ccc; border-radius: 10px; padding: 20px; text-align: center; cursor: pointer; margin-bottom: 10px; background: #f9f9f9; }
        .file-upload-wrapper input[type="file"] { display: none; }
        .preview-img { max-width: 100%; max-height: 150px; margin-top: 10px; border-radius: 5px; display: none; }
        .modal-btns { display: flex; gap: 10px; justify-content: flex-end; }
        .btn-cancel { background: #eee; color: #555; }
        .btn-submit { background: #007bff; color: white; }
    </style>
</head>
<body>
    <div class="container">
        <span class="top-links">
            <a class="test" href="/bark-test">알림 테스트</a>
            <a href="/logout">로그아웃</a>
        </span>
        <h1>🍸 Calli's Bar 관리자</h1>

        <ul>
            {% for item in menu %}
            <li>
                {% if item.thumb %}
                <img src="{{ item.thumb }}" style="width:50px; height:50px; border-radius:5px; object-fit:cover;">
                {% else %}
                <div style="width:50px; height:50px; border-radius:5px; background:#eee; display:flex; justify-content:center; align-items:center; font-size:10px; color:#999;">No Img</div>
                {% endif %}
                <div class="item-info">
                    <div class="item-name">{{ item.name }}</div>
                    <div class="item-subtitle">{{ item.subtitle }}</div>
                    <div class="item-recipe">(비밀) {{ item.description }}</div>
                </div>
                <div class="actions">
                    <button type="button" class="edit" onclick="openEditModal({{ item.id }})">✏️</button>
                    <form method="POST" style="display:inline;">
                        <input type="hidden" name="action" value="move_up">
                        <input type="hidden" name="id" value="{{ item.id }}">
                        <button type="submit" class="move">▲</button>
                    </form>
                    <form method="POST" style="display:inline;">
                        <input type="hidden" name="action" value="move_down">
                        <input type="hidden" name="id" value="{{ item.id }}">
                        <button type="submit" class="move">▼</button>
                    </form>
                    <form method="POST" style="display:inline;" onsubmit="return confirm('삭제할까요?');">
                        <input type="hidden" name="action" value="delete">
                        <input type="hidden" name="id" value="{{ item.id }}">
                        <button type="submit" class="delete">🗑️</button>
                    </form>
                </div>
            </li>
            {% endfor %}
        </ul>
        <a href="/" style="display:inline-block; margin-top:20px; color:#007bff; text-decoration:none;">← 메인으로</a>
    </div>

    <button class="fab" onclick="openAddModal()">+</button>

    <div class="modal" id="addModal">
        <div class="modal-content">
            <h2 id="modalTitle">새 메뉴 추가</h2>
            <form method="POST" id="addForm">
                <input type="hidden" name="action" id="formAction" value="add">
                <input type="hidden" name="id" id="formId" value="">
                <input type="text" name="name" id="f_name" placeholder="칵테일 이름 (필수)" required>
                <input type="text" name="subtitle" id="f_subtitle" placeholder="부제목 (손님에게 보이는 설명)">
                <textarea name="description" id="f_description" placeholder="레시피 (나만 보임, 주문 알림에 같이 옴)"></textarea>
                <div class="file-upload-wrapper" onclick="document.getElementById('img_file').click()">
                    <div id="upload-text">📸 눌러서 사진 선택</div>
                    <img id="preview" class="preview-img">
                    <input type="file" id="img_file" accept="image/*" onchange="previewImage(this)">
                    <input type="hidden" name="img_data" id="img_data">
                </div>
                <label id="removeRow" style="display:none; margin-bottom:10px; font-size:0.9rem;">
                    <input type="checkbox" name="remove_img" value="1" id="f_remove" style="width:auto; margin:0 6px 0 0;">현재 사진 삭제
                </label>
                <div class="modal-btns">
                    <button type="button" class="btn-cancel" onclick="closeAddModal(true)">취소</button>
                    <button type="submit" class="btn-submit" id="submitBtn">추가하기</button>
                </div>
            </form>
        </div>
    </div>

    <script>
        const ITEMS = {{ items|tojson }};
        let mode = 'add';
        let editId = null;
        const $ = (id) => document.getElementById(id);

        function draftKey() { return mode === 'add' ? 'draft_add' : 'draft_edit_' + editId; }

        function showPreview(src) {
            const p = $('preview');
            if (src) {
                p.src = src;
                p.style.display = 'block';
                $('upload-text').style.display = 'none';
            } else {
                p.removeAttribute('src');
                p.style.display = 'none';
                $('upload-text').style.display = 'block';
            }
        }

        // 쓰던 내용을 폰 브라우저에 임시저장 (새로고침/탭 재로딩에도 남음)
        function saveDraft() {
            if ($('addModal').style.display !== 'flex') return;
            try {
                localStorage.setItem(draftKey(), JSON.stringify({
                    name: $('f_name').value,
                    subtitle: $('f_subtitle').value,
                    description: $('f_description').value,
                    img_data: $('img_data').value,
                    remove: $('f_remove').checked
                }));
            } catch (e) {}
        }

        function loadDraft() {
            try { return JSON.parse(localStorage.getItem(draftKey()) || 'null'); } catch (e) { return null; }
        }

        function openModal(newMode, id) {
            mode = newMode;
            editId = id || null;
            const item = id ? ITEMS.find(x => x.id === id) : null;
            if (newMode === 'edit' && !item) return;
            $('modalTitle').innerText = item ? '메뉴 수정' : '새 메뉴 추가';
            $('submitBtn').innerText = item ? '저장하기' : '추가하기';
            $('formAction').value = item ? 'edit' : 'add';
            $('formId').value = item ? item.id : '';
            $('removeRow').style.display = (item && item.thumb) ? 'block' : 'none';

            const d = loadDraft();
            $('f_name').value = d ? d.name : (item ? item.name : '');
            $('f_subtitle').value = d ? d.subtitle : (item ? item.subtitle : '');
            $('f_description').value = d ? d.description : (item ? item.description : '');
            $('img_data').value = d ? (d.img_data || '') : '';
            $('f_remove').checked = d ? !!d.remove : false;
            $('img_file').value = '';

            let src = $('img_data').value;
            if (!src && item && item.thumb && !$('f_remove').checked) src = item.thumb;
            showPreview(src);

            $('addModal').style.display = 'flex';
            try { localStorage.setItem('open_modal', JSON.stringify({ mode: mode, id: editId })); } catch (e) {}
        }

        function openAddModal() { openModal('add'); }
        function openEditModal(id) { openModal('edit', id); }

        function closeAddModal(discard) {
            if (discard) {
                try { localStorage.removeItem(draftKey()); } catch (e) {}
            }
            try { localStorage.removeItem('open_modal'); } catch (e) {}
            $('addModal').style.display = 'none';
        }

        ['f_name', 'f_subtitle', 'f_description'].forEach(id => $(id).addEventListener('input', saveDraft));
        $('f_remove').addEventListener('change', saveDraft);
        document.addEventListener('visibilitychange', saveDraft);
        window.addEventListener('pagehide', saveDraft);

        // 저장 버튼을 누르면 "저장 성공 확인 전까지" 임시저장본을 남겨둠
        $('addForm').addEventListener('submit', function () {
            saveDraft();
            try { localStorage.setItem('pending_clear', draftKey()); } catch (e) {}
        });

        // 열려 있는 동안 서버가 잠들지 않게 4분마다 깨움
        setInterval(function () { fetch('/ping').catch(function () {}); }, 4 * 60 * 1000);
        document.addEventListener('visibilitychange', function () {
            if (!document.hidden) fetch('/ping').catch(function () {});
        });

        // 페이지가 열릴 때: 저장 성공 직후면 임시저장 삭제, 아니면 쓰던 창 복원
        (function init() {
            try {
                if (new URLSearchParams(location.search).get('saved')) {
                    const k = localStorage.getItem('pending_clear');
                    if (k) localStorage.removeItem(k);
                    localStorage.removeItem('pending_clear');
                    localStorage.removeItem('open_modal');
                    history.replaceState(null, '', location.pathname);
                    return;
                }
                const om = JSON.parse(localStorage.getItem('open_modal') || 'null');
                if (om) {
                    if (om.mode === 'edit' && !ITEMS.find(x => x.id === om.id)) {
                        localStorage.removeItem('open_modal');
                    } else {
                        openModal(om.mode, om.id);
                    }
                }
            } catch (e) {}
        })();
        // 사진을 400px 이하로 줄여서 저장 (용량 절약)
        function previewImage(input) {
            const preview = document.getElementById('preview');
            const uploadText = document.getElementById('upload-text');
            const hidden = document.getElementById('img_data');
            hidden.value = '';
            if (!(input.files && input.files[0])) return;
            const url = URL.createObjectURL(input.files[0]);
            const img = new Image();
            img.onload = function() {
                const max = 400;
                const scale = Math.min(1, max / Math.max(img.width, img.height));
                const canvas = document.createElement('canvas');
                canvas.width = Math.round(img.width * scale);
                canvas.height = Math.round(img.height * scale);
                canvas.getContext('2d').drawImage(img, 0, 0, canvas.width, canvas.height);
                const data = canvas.toDataURL('image/jpeg', 0.8);
                hidden.value = data;
                preview.src = data;
                preview.style.display = 'block';
                uploadText.style.display = 'none';
                $('f_remove').checked = false;
                saveDraft();
                URL.revokeObjectURL(url);
            };
            img.onerror = function() { alert('이 사진은 불러올 수 없어요. 다른 사진을 선택해 주세요.'); };
            img.src = url;
        }
    </script>
</body>
</html>
"""

if __name__ == '__main__':
    port = int(os.environ.get("PORT", 5000))
    app.run(host='0.0.0.0', port=port, debug=False)
