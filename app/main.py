import os
import json
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
import asyncpg
import redis.asyncio as redis
from minio import Minio
from dotenv import load_dotenv

load_dotenv()

app = FastAPI(title="Robot Control Server")

# Хранилище активных WebSocket соединений
esp_connections = {}  # robot_name -> websocket
app_connections = {}  # app_id -> websocket


@app.on_event("startup")
async def startup():
    # Подключение к PostgreSQL
    app.state.pg = await asyncpg.create_pool(
        f"postgresql://{os.getenv('POSTGRES_USER')}:{os.getenv('POSTGRES_PASSWORD')}@localhost:5432/{os.getenv('POSTGRES_DB')}"
    )

    # Подключение к Redis - ТОЖЕ НА localhost
    app.state.redis = redis.from_url(
        "redis://localhost:6379",  # ← изменил здесь
        decode_responses=True
    )

    # Подключение к MinIO
    app.state.minio = Minio(
        "localhost:9000",  # ← и здесь localhost вместо minio
        access_key=os.getenv('MINIO_ROOT_USER'),
        secret_key=os.getenv('MINIO_ROOT_PASSWORD'),
        secure=False
    )

    print("✅ Сервер запущен. Подключено к PostgreSQL, Redis, MinIO")

@app.on_event("shutdown")
async def shutdown():
    await app.state.pg.close()
    await app.state.redis.close()
    print("✅ Сервер остановлен")

# =====================================================
# REST API endpoints (для проверки)
# =====================================================

@app.get("/health")
async def health():
    return {
        "status": "ok",
        "service": "robot-server",
        "version": "1.0.0"
    }

@app.get("/robots")
async def list_robots():
    """Список всех роботов"""
    async with app.state.pg.acquire() as conn:
        rows = await conn.fetch("SELECT robot_name, is_online, last_seen FROM robots ORDER BY robot_name")
        return [dict(row) for row in rows]

@app.get("/robots/{robot_name}")
async def get_robot(robot_name: str):
    """Информация о конкретном роботе"""
    async with app.state.pg.acquire() as conn:
        row = await conn.fetchrow("SELECT * FROM robots WHERE robot_name = $1", robot_name)
        if not row:
            return {"error": "Robot not found"}, 404
        return dict(row)

# =====================================================
# WebSocket для ESP32 (машинка)
# =====================================================

@app.websocket("/ws/esp")
async def websocket_esp(websocket: WebSocket):
    await websocket.accept()
    
    try:
        # Первое сообщение должно содержать имя робота
        data = await websocket.receive_text()
        try:
            msg = json.loads(data)
            robot_name = msg.get("robot_name")
        except:
            robot_name = data  # если просто строка
        
        if not robot_name:
            await websocket.send_text(json.dumps({"error": "robot_name required"}))
            await websocket.close()
            return
        
        # Регистрируем робота в БД (если новый)
        async with app.state.pg.acquire() as conn:
            # Пытаемся найти
            robot = await conn.fetchrow(
                "SELECT * FROM robots WHERE robot_name = $1",
                robot_name
            )
            
            if not robot:
                # Новый робот
                robot = await conn.fetchrow(
                    """INSERT INTO robots (robot_name, mac_address, is_online, last_seen) 
                       VALUES ($1, $2, TRUE, NOW()) 
                       RETURNING *""",
                    robot_name,
                    websocket.headers.get("x-mac-address", "unknown")
                )
                print(f"🆕 Новый робот зарегистрирован: {robot_name}")
            else:
                # Существующий - обновляем статус
                await conn.execute(
                    "UPDATE robots SET is_online = TRUE, last_seen = NOW() WHERE robot_name = $1",
                    robot_name
                )
                print(f"🔄 Робот подключился: {robot_name}")
        
        # Сохраняем соединение
        esp_connections[robot_name] = websocket
        
        # Подтверждение
        await websocket.send_text(json.dumps({
            "status": "connected",
            "robot_name": robot_name,
            "message": "Добро пожаловать в сеть роботов!"
        }))
        
        # Основной цикл приема сообщений от ESP32
        while True:
            data = await websocket.receive_text()
            try:
                msg = json.loads(data)
                print(f"📡 [{robot_name}] → {msg}")
                
                # Здесь будем обрабатывать данные от робота
                # (сенсоры, фото, статус)
                
                # Простой эхо-ответ
                await websocket.send_text(json.dumps({
                    "status": "ok",
                    "received": msg
                }))
                
            except json.JSONDecodeError:
                print(f"📡 [{robot_name}] → {data}")
                await websocket.send_text(f"Echo: {data}")
    
    except WebSocketDisconnect:
        print(f"❌ Робот отключился: {robot_name}")
        # Удаляем из активных соединений
        if robot_name in esp_connections:
            del esp_connections[robot_name]
        
        # Обновляем статус в БД
        async with app.state.pg.acquire() as conn:
            await conn.execute(
                "UPDATE robots SET is_online = FALSE WHERE robot_name = $1",
                robot_name
            )

# =====================================================
# WebSocket для Android приложения
# =====================================================

@app.websocket("/ws/app")
async def websocket_app(websocket: WebSocket):
    await websocket.accept()
    
    try:
        # Авторизация/идентификация приложения
        data = await websocket.receive_text()
        try:
            msg = json.loads(data)
            app_id = msg.get("app_id", f"app_{id(websocket)}")
            target_robot = msg.get("target_robot")
        except:
            app_id = f"app_{id(websocket)}"
            target_robot = None
        
        # Сохраняем соединение
        app_connections[app_id] = websocket
        print(f"📱 Приложение подключилось: {app_id}, цель: {target_robot}")
        
        await websocket.send_text(json.dumps({
            "status": "connected",
            "app_id": app_id,
            "message": "Подключено к серверу роботов"
        }))
        
        # Основной цикл: приложение шлет команды для робота
        while True:
            data = await websocket.receive_text()
            try:
                msg = json.loads(data)
                print(f"📱 [{app_id}] → {msg}")
                
                # Проверяем, есть ли команда для конкретного робота
                cmd_robot = msg.get("robot", target_robot)
                if not cmd_robot:
                    await websocket.send_text(json.dumps({"error": "no robot specified"}))
                    continue
                
                # Ищем подключение робота
                robot_ws = esp_connections.get(cmd_robot)
                if robot_ws:
                    # Пересылаем команду роботу
                    await robot_ws.send_text(json.dumps(msg.get("command", {})))
                    
                    # Подтверждение приложению
                    await websocket.send_text(json.dumps({
                        "status": "sent",
                        "robot": cmd_robot,
                        "message": "Команда отправлена роботу"
                    }))
                else:
                    await websocket.send_text(json.dumps({
                        "error": "robot offline",
                        "robot": cmd_robot
                    }))
            
            except json.JSONDecodeError:
                await websocket.send_text(json.dumps({"error": "invalid json"}))
    
    except WebSocketDisconnect:
        print(f"❌ Приложение отключилось: {app_id}")
        if app_id in app_connections:
            del app_connections[app_id]

# =====================================================
# Запуск (если файл запущен напрямую)
# =====================================================
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)

