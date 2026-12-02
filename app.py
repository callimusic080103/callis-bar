from flask import Flask, render_template_string, request, jsonify, redirect, url_for, session
import json
import os
import requests
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.secret_key = 'super_secret_key_1234'

# ==========================================
# ⭐️ 텔레그램 봇 설정 (여기에 본인 토큰 입력)
# ==========================================
TELEGRAM_TOKEN = "여기에_봇_토큰_입력"
TELEGRAM_CHAT_ID = "여기에_챗_ID_입력"

# ⭐️ 관리자 핀번호 (0907로 변경)
ADMIN_PIN = "0907"
MENU_FILE = 'menu.json'

# ⭐️ 이미지 업로드 폴더 설정
UPLOAD_FOLDER = 'uploads'
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
os.makedirs(UPLOAD_FOLDER, exist_ok=True) # 폴더가 없으면 자동 생성

def load_menu():
    if os.path.exists(MENU_FILE):
        with open(MENU_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    return [
        {"id": 1, "name": "나래 하이볼", "subtitle": "깔끔하고 시원한 위스키 하이볼", "description": "산토리 위스키 45ml, 탄산수 120ml", "img": ""},
        {"id": 2, "name": "어쿠스틱 드링크", "subtitle": "달콤하고 부드러운 과일 칵테일", "description": "보드카 30ml, 크랜베리 주스 60ml", "img": ""},
    ]

def save_menu(menu):
    with open(MENU_FILE, 'w', encoding='utf-8') as f:
        json.dump(menu, f, ensure_ascii=False, indent=2)

# ==========================================
# ⭐️ 라우팅
# ==========================================
@app.route('/')
def index():
    menu = load_menu()
    # 손님에게는 레시피(description)를 숨기고 전달
    public_menu = [{"id": m["id"], "name": m["name"], "subtitle": m.get("subtitle", ""), "img": m.get("img", "")} for m in menu]
    return render_template_string(INDEX_HTML, menu_json=json.dumps(public_menu, ensure_ascii=False))

@app.route('/order', methods=['POST'])
def order():
    data = request.json
    menu = load_menu()
    
    try:
        message = "🔔 *새로운 주문이 들어왔습니다!*\n\n"
        for item in data['items']:
            original = next((m for m in menu if m['id'] == item['id']), None)
            recipe = original.get('description', '레시피 없음') if original else '레시피 없음'
            message += f"▪️ *{item['name']}* x {item['qty']}개\n"
            message += f"   ㄴ `{recipe}`\n\n"
        message += f"💰 총 {data['total']}개 주문"
        url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
        requests.post(url, json={"chat_id": TELEGRAM_CHAT_ID, "text": message, "parse_mode": "Markdown"})
    except Exception as e:
        print(f"❌ 텔레그램 전송 실패: {e}")
    return jsonify({"status": "success"})

@app.route('/login', methods=['POST'])
def login():
    if request.form.get('pin') == ADMIN_PIN:
        session['admin'] = True
        return redirect(url_for('admin'))
    return "<script>alert('❌ 핀번호 오류'); history.back();</script>"

@app.route('/logout')
def logout():
    session.pop('admin', None)
    return redirect(url_for('index'))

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
            
            # ⭐️ 이미지 업로드 처리
            img_file = request.files.get('img_file')
            img_url = ""
            if img_file and img_file.filename != "":
                filename = secure_filename(img_file.filename)
                # 파일명 충돌 방지를 위해 랜덤 접두사 추가
                unique_filename = f"{os.urandom(4).hex()}_{filename}"
                img_file.save(os.path.join(app.config['UPLOAD_FOLDER'], unique_filename))
                img_url = f"/uploads/{unique_filename}"
            
            new_id = max([m['id'] for m in menu], default=0) + 1
            menu.append({"id": new_id, "name": name, "subtitle": subtitle, "description": description, "img": img_url})
        
        elif action == 'delete':
            item_id = int(request.form.get('id'))
            menu = [m for m in menu if m['id'] != item_id]
        
        elif action == 'move_up':
            item_id = int(request.form.get('id'))
            idx = next(i for i, m in enumerate(menu) if m['id'] == item_id)
            if idx > 0:
                menu[idx], menu[idx-1] = menu[idx-1], menu[idx]
        
        elif action == 'move_down':
            item_id = int(request.form.get('id'))
            idx = next(i for i, m in enumerate(menu) if m['id'] == item_id)
            if idx < len(menu) - 1:
                menu[idx], menu[idx+1] = menu[idx+1], menu[idx]
                
        save_menu(menu)
        return redirect(url_for('admin'))
    
    return render_template_string(ADMIN_HTML, menu=menu)

# ⭐️ 이미지 파일 서빙 라우트 (업로드된 이미지를 보여주기 위함)
@app.route('/uploads/<filename>')
def uploaded_file(filename):
    from flask import send_from_directory
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename)

# ==========================================
# ⭐️ HTML 템플릿 (메인 화면)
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
        .menu-img { width: 60px; height: 60px; border-radius: 8px; object-fit: cover; background: #eee; margin-right: 15px; }
        .menu-info { flex: 1; }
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
        <button class="order-btn" id="orderBtn" onclick="submitOrder()">주문하기 (0개)</button>
    </div>
</div>

<div class="modal-overlay" id="adminModal">
    <div class="modal-box">
        <h2>🔒 관리자 인증</h2>
        <input type="password" id="pinInput" class="pin-input" maxlength="4" placeholder="****">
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

    function renderMenu() {
        const list = document.getElementById('menuList');
        list.innerHTML = '';
        menuData.forEach(item => {
            const qty = cart[item.id] || 0;
            // ⭐️ 이미지가 없으면 기본 이미지 표시
            const imgSrc = item.img ? item.img : 'https://via.placeholder.com/60?text=No+Image';
            
            const div = document.createElement('div');
            div.className = 'menu-item';
            div.innerHTML = `
                <img src="${imgSrc}" class="menu-img">
                <div class="menu-info">
                    <div class="menu-name">${item.name}</div>
                    <div class="menu-subtitle">${item.subtitle}</div>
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
        const orderItems = menuData.filter(item => cart[item.id] > 0).map(item => ({
            id: item.id, name: item.name, qty: cart[item.id]
        }));

        fetch('/order', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ items: orderItems, total: totalItems })
        })
        .then(res => res.json())
        .then(data => {
            alert("✅ 주문이 완료되었습니다!\\n잠시만 기다려주세요.");
            cart = {};
            renderMenu();
            updateOrderButton();
        })
        .catch(err => alert("❌ 오류 발생"));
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
# ⭐️ 관리자 HTML 템플릿 (가격 제거 + 이미지 업로드)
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
        .logout { float: right; font-size: 0.8rem; color: #dc3545; text-decoration: underline; cursor: pointer; }
        
        .fab { position: fixed; bottom: 30px; right: 30px; width: 60px; height: 60px; border-radius: 50%; background: #007bff; color: white; font-size: 2rem; border: none; box-shadow: 0 4px 15px rgba(0,123,255,0.4); cursor: pointer; display: flex; justify-content: center; align-items: center; }
        
        ul { list-style: none; padding: 0; }
        li { display: flex; justify-content: space-between; align-items: center; padding: 15px 0; border-bottom: 1px solid #eee; }
        .item-info { flex: 1; margin-left: 10px; }
        .item-name { font-weight: bold; font-size: 1rem; }
        .item-subtitle { font-size: 0.8rem; color: #666; }
        .item-recipe { font-size: 0.75rem; color: #aaa; font-style: italic; }
        .actions { display: flex; gap: 5px; }
        button { padding: 8px 12px; border: none; border-radius: 5px; cursor: pointer; font-weight: bold; }
        .delete { background: #dc3545; color: white; }
        .move { background: #6c757d; color: white; font-size: 1rem; }
        
        .modal { display: none; position: fixed; top: 0; left: 0; width: 100%; height: 100%; background: rgba(0,0,0,0.5); justify-content: center; align-items: center; z-index: 1000; }
        .modal-content { background: white; padding: 25px; border-radius: 10px; width: 90%; max-width: 400px; }
        .modal-content h2 { margin-bottom: 15px; font-size: 1.2rem; }
        .modal-content input, .modal-content textarea { width: 100%; padding: 10px; margin-bottom: 10px; border: 1px solid #ddd; border-radius: 5px; box-sizing: border-box; }
        .modal-content textarea { height: 80px; resize: none; }
        
        /* ⭐️ 이미지 업로드 UI */
        .file-upload-wrapper {
            border: 2px dashed #ccc;
            border-radius: 10px;
            padding: 20px;
            text-align: center;
            cursor: pointer;
            margin-bottom: 10px;
            background: #f9f9f9;
        }
        .file-upload-wrapper:hover { background: #f0f0f0; }
        .file-upload-wrapper input[type="file"] { display: none; }
        .preview-img { max-width: 100%; max-height: 150px; margin-top: 10px; border-radius: 5px; display: none; }
        
        .modal-btns { display: flex; gap: 10px; justify-content: flex-end; }
        .btn-cancel { background: #eee; color: #555; }
        .btn-submit { background: #007bff; color: white; }
    </style>
</head>
<body>
    <div class="container">
        <span class="logout" onclick="location.href='/logout'">로그아웃</span>
        <h1>🍸 Calli's Bar 메뉴 관리자</h1>
        
        <ul>
            {% for item in menu %}
            <li>
                {% if item.img %}
                <img src="{{ item.img }}" style="width:50px; height:50px; border-radius:5px; object-fit:cover;">
                {% else %}
                <div style="width:50px; height:50px; border-radius:5px; background:#eee; display:flex; justify-content:center; align-items:center; font-size:10px; color:#999;">No Img</div>
                {% endif %}
                <div class="item-info">
                    <div class="item-name">{{ item.name }}</div>
                    <div class="item-subtitle">{{ item.subtitle }}</div>
                    <div class="item-recipe">(비밀) {{ item.description }}</div>
                </div>
                <div class="actions">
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
                    <form method="POST" style="display:inline;">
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
            <h2>새 메뉴 추가</h2>
            <form method="POST" enctype="multipart/form-data">
                <input type="hidden" name="action" value="add">
                <input type="text" name="name" placeholder="칵테일 이름 (필수)" required>
                <input type="text" name="subtitle" placeholder="부제목 (고객용 설명)">
                <textarea name="description" placeholder="레시피 (관리자용, 주문 시 텔레그램 전송)"></textarea>
                
                <!-- ⭐️ 이미지 업로드 UI -->
                <div class="file-upload-wrapper" onclick="document.getElementById('img_file').click()">
                    <div id="upload-text">📸 클릭해서 이미지 선택</div>
                    <img id="preview" class="preview-img">
                    <input type="file" name="img_file" id="img_file" accept="image/*" onchange="previewImage(this)">
                </div>

                <div class="modal-btns">
                    <button type="button" class="btn-cancel" onclick="closeAddModal()">취소</button>
                    <button type="submit" class="btn-submit">추가하기</button>
                </div>
            </form>
        </div>
    </div>

    <script>
        function openAddModal() { document.getElementById('addModal').style.display = 'flex'; }
        function closeAddModal() { document.getElementById('addModal').style.display = 'none'; }
        
        // ⭐️ 이미지 미리보기 기능
        function previewImage(input) {
            const preview = document.getElementById('preview');
            const uploadText = document.getElementById('upload-text');
            
            if (input.files && input.files[0]) {
                const reader = new FileReader();
                reader.onload = function(e) {
                    preview.src = e.target.result;
                    preview.style.display = 'block';
                    uploadText.style.display = 'none';
                }
                reader.readAsDataURL(input.files[0]);
            }
        }
    </script>
</body>
</html>
"""

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=True)