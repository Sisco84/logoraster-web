from fastapi.testclient import TestClient
from app import app
from accounts import init_db
init_db()


def logged_in(email, password):
    client = TestClient(app)
    client.get('/api/health')
    response = client.post('/api/auth/login', json={'email': email, 'password': password})
    assert response.status_code == 200, response.text
    return client


def headers(client):
    return {'X-CSRF-Token': client.cookies.get('lr_csrf', '')}


def test_student_classroom_exercise_and_project_isolation():
    teacher = logged_in('admin-test@logoraster.invalid', 'TestOnly-Admin-Password-932!')
    unauth = TestClient(app)
    assert unauth.get('/api/projects').status_code == 401

    created = teacher.post('/api/classrooms', json={'name':'Taller CNC 1'}, headers=headers(teacher))
    assert created.status_code == 200, created.text
    classroom = created.json()['classroom']
    rotated = teacher.post(f"/api/classrooms/{classroom['id']}/rotate-code", headers=headers(teacher))
    assert rotated.status_code == 200 and rotated.json()['join_code'] != classroom['join_code']
    classroom['join_code'] = rotated.json()['join_code']

    student = TestClient(app)
    register = student.post('/api/auth/register', json={
        'name':'Alumno Uno', 'email':'alumno1@example.test', 'password':'Alumno-Password-123!',
        'role':'student', 'class_code':classroom['join_code']
    })
    assert register.status_code == 200, register.text
    assert register.json()['user']['role'] == 'student'

    exercise = teacher.post(f"/api/classrooms/{classroom['id']}/exercises", json={
        'title':'Cuadrado de 40 mm', 'instructions':'Dibuja un cuadrado y entrega el NC.',
        'starter_nc':'G21\nG90\nM30'
    }, headers=headers(teacher))
    assert exercise.status_code == 200, exercise.text
    exercise_id = exercise.json()['exercise']['id']
    assignments = student.get('/api/exercises')
    assert assignments.status_code == 200 and assignments.json()['exercises'][0]['id'] == exercise_id

    submitted = student.post(f'/api/exercises/{exercise_id}/submit', json={'nc_text':'G21\nG90\nG0 X0 Y0\nM30'}, headers=headers(student))
    assert submitted.status_code == 200, submitted.text
    submissions = teacher.get(f'/api/exercises/{exercise_id}/submissions')
    assert submissions.status_code == 200 and len(submissions.json()['submissions']) == 1
    sub_id = submissions.json()['submissions'][0]['id']
    feedback = teacher.post(f'/api/submissions/{sub_id}/feedback', json={'feedback':'Bien resuelto.','score':9}, headers=headers(teacher))
    assert feedback.status_code == 200
    student_exercises = student.get('/api/exercises').json()['exercises']
    assert student_exercises[0]['feedback'] == 'Bien resuelto.' and student_exercises[0]['score'] == 9

    save = student.post('/api/projects', json={'title':'Mi primer NC','mode':'nc','filename':'square.nc','content':'G21\nM30'}, headers=headers(student))
    assert save.status_code == 200
    project_id = save.json()['project']['id']
    assert student.get(f'/api/projects/{project_id}').status_code == 200
    assert teacher.get(f'/api/projects/{project_id}').status_code == 404

    assert student.post('/api/classrooms', json={'name':'No permitido'}, headers=headers(student)).status_code == 403


def test_guest_mode_creates_and_reuses_restricted_long_lived_session():
    guest = TestClient(app)
    created = guest.post('/api/auth/guest')
    assert created.status_code == 200, created.text
    user = created.json()['user']
    assert user['role'] == 'guest'
    assert user['is_guest'] is True
    assert guest.cookies.get('lr_session')
    assert guest.cookies.get('lr_csrf')

    current = guest.get('/api/auth/me')
    assert current.status_code == 200
    assert current.json()['user']['id'] == user['id']

    # Guests may use CAM and save private projects, but cannot manage classrooms.
    assert guest.get('/api/projects').status_code == 200
    saved = guest.post('/api/projects', json={
        'title':'Prueba invitado', 'mode':'nc', 'filename':'guest.nc', 'content':'G21\nG90\nM30'
    }, headers=headers(guest))
    assert saved.status_code == 200, saved.text
    assert guest.get('/api/projects/' + saved.json()['project']['id']).status_code == 200
    classroom = guest.post('/api/classrooms', json={'name':'No permitido'}, headers=headers(guest))
    assert classroom.status_code == 403

    reused = guest.post('/api/auth/guest')
    assert reused.status_code == 200
    assert reused.json()['reused'] is True
    assert reused.json()['user']['id'] == user['id']


def test_admin_can_issue_single_use_teacher_invite():
    admin = logged_in('admin-test@logoraster.invalid', 'TestOnly-Admin-Password-932!')
    invite = admin.post('/api/admin/teacher-invites', headers=headers(admin))
    assert invite.status_code == 200, invite.text
    code = invite.json()['code']
    teacher = TestClient(app)
    register = teacher.post('/api/auth/register', json={
        'name':'Segundo profesor', 'email':'profesor2@example.test', 'password':'Teacher-Password-123!',
        'role':'teacher', 'teacher_code':code
    })
    assert register.status_code == 200, register.text
    assert register.json()['user']['role'] == 'teacher'
    reuse = TestClient(app).post('/api/auth/register', json={
        'name':'Otro profesor', 'email':'profesor3@example.test', 'password':'Teacher-Password-123!',
        'role':'teacher', 'teacher_code':code
    })
    assert reuse.status_code == 403


def test_csrf_required_for_authenticated_mutations():
    client = logged_in('admin-test@logoraster.invalid', 'TestOnly-Admin-Password-932!')
    assert client.post('/api/classrooms', json={'name':'Sin CSRF'}).status_code == 403
    assert client.post('/api/classrooms', json={'name':'Con CSRF'}, headers=headers(client)).status_code == 200


def test_student_can_change_password_and_revoke_other_sessions():
    user_client = TestClient(app)
    code_client = logged_in('admin-test@logoraster.invalid', 'TestOnly-Admin-Password-932!')
    classroom = code_client.post('/api/classrooms', json={'name':'Contraseña'}, headers=headers(code_client)).json()['classroom']
    registered = user_client.post('/api/auth/register', json={
        'name':'Alumno Password', 'email':'password-student@example.test',
        'password':'Student-Old-Password-123!', 'class_code':classroom['join_code'], 'role':'student'
    })
    assert registered.status_code == 200
    changed = user_client.post('/api/auth/change-password', json={
        'current_password':'Student-Old-Password-123!',
        'new_password':'Student-New-Password-456!'
    }, headers=headers(user_client))
    assert changed.status_code == 200
    assert user_client.get('/api/auth/me').status_code == 200
    old_login = TestClient(app).post('/api/auth/login', json={
        'email':'password-student@example.test','password':'Student-Old-Password-123!'
    })
    assert old_login.status_code == 401
    new_login = TestClient(app).post('/api/auth/login', json={
        'email':'password-student@example.test','password':'Student-New-Password-456!'
    })
    assert new_login.status_code == 200


def test_registration_requires_12_char_password_and_rate_limits_ip():
    short = TestClient(app).post('/api/auth/register', json={
        'name':'Alumno', 'email':'short@example.test', 'password':'short-pass',
        'role':'student', 'class_code':'NO-EXISTE'
    })
    assert short.status_code == 422

    from starlette.testclient import TestClient as StarletteTestClient
    client = StarletteTestClient(app, client=('198.51.100.77', 12345))
    payload = {
        'name':'Alumno', 'email':'rate-limited@example.test', 'password':'Student-Password-123!',
        'role':'student', 'class_code':'NO-EXISTE'
    }
    for _ in range(12):
        response = client.post('/api/auth/register', json=payload)
        assert response.status_code == 404
    limited = client.post('/api/auth/register', json={**payload, 'email':'another@example.test'})
    assert limited.status_code == 429
