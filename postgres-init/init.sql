-- Создаем базу данных (если не создалась автоматически)
CREATE DATABASE robot;

-- Подключаемся к ней
\c robot;

-- Включаем расширение для UUID (пригодится)
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- =====================================================
-- ТАБЛИЦА: Роботы (машинки)
-- =====================================================
CREATE TABLE robots (
    id SERIAL PRIMARY KEY,
    robot_name VARCHAR(50) UNIQUE NOT NULL,      -- "alisa_1", "bender_2"
    mac_address VARCHAR(17),                      -- аппаратный адрес
    firmware_version VARCHAR(20),
    created_at TIMESTAMP DEFAULT NOW(),
    last_seen TIMESTAMP,
    is_online BOOLEAN DEFAULT FALSE,
    battery_level INT DEFAULT 100,                -- 0-100%
    settings JSONB DEFAULT '{"volume": 70, "language": "ru"}'::jsonb,
    total_distance FLOAT DEFAULT 0,                -- в метрах
    total_commands INT DEFAULT 0
);

-- =====================================================
-- ТАБЛИЦА: Пользователи (люди, которые играют)
-- =====================================================
CREATE TABLE users (
    id SERIAL PRIMARY KEY,
    name VARCHAR(100) NOT NULL,                    -- "Папа", "Маша"
    created_at TIMESTAMP DEFAULT NOW(),
    last_seen TIMESTAMP,
    total_interactions INT DEFAULT 0,
    
    -- Для распознавания лиц (потом)
    face_embedding BYTEA,                           -- вектор лица
    face_image_path VARCHAR(255)                     -- ссылка на фото
);

-- =====================================================
-- ТАБЛИЦА: Места (локации)
-- =====================================================
CREATE TABLE locations (
    id SERIAL PRIMARY KEY,
    name VARCHAR(100) NOT NULL,                     -- "Кухня", "Комната дочери"
    robot_id INT REFERENCES robots(id),              -- кто запомнил
    created_at TIMESTAMP DEFAULT NOW(),
    
    -- Координаты (в метрах от стартовой точки)
    pos_x FLOAT NOT NULL,
    pos_y FLOAT NOT NULL,
    pos_angle FLOAT,                                 -- в какую сторону смотрела
    
    -- Сенсорная подпись для верификации
    sensor_signature JSONB,                          -- показания УЗ/ИК
    
    -- Фото места (опционально)
    image_path VARCHAR(255)
);

-- =====================================================
-- ТАБЛИЦА: Маршруты (пути между точками)
-- =====================================================
CREATE TABLE routes (
    id SERIAL PRIMARY KEY,
    name VARCHAR(100),                               -- "Дорога на кухню"
    robot_id INT REFERENCES robots(id),
    from_location_id INT REFERENCES locations(id),
    to_location_id INT REFERENCES locations(id),
    created_at TIMESTAMP DEFAULT NOW(),
    
    -- Весь путь как массив точек в JSON
    waypoints JSONB NOT NULL,                        -- [{x:1.2, y:0.5, angle:90}, ...]
    
    times_used INT DEFAULT 0,
    last_used TIMESTAMP
);

-- =====================================================
-- ТАБЛИЦА: Медиа (фото/видео)
-- =====================================================
CREATE TABLE media (
    id SERIAL PRIMARY KEY,
    type VARCHAR(10) NOT NULL,                       -- 'photo' или 'video'
    file_path VARCHAR(255) NOT NULL,                  -- путь в MinIO
    thumbnail_path VARCHAR(255),                       -- превью
    created_at TIMESTAMP DEFAULT NOW(),
    
    robot_id INT REFERENCES robots(id),                -- кто снял
    location_id INT REFERENCES locations(id),          -- где снято
    user_id INT REFERENCES users(id),                  -- кто был рядом
    
    size_bytes BIGINT,                                 -- размер файла
    duration_seconds INT,                              -- для видео
    
    tags TEXT[],                                       -- массив тегов
    description TEXT
);

-- =====================================================
-- ТАБЛИЦА: Сессии игр
-- =====================================================
CREATE TABLE play_sessions (
    id SERIAL PRIMARY KEY,
    robot_id INT REFERENCES robots(id),
    user_id INT REFERENCES users(id),
    start_time TIMESTAMP DEFAULT NOW(),
    end_time TIMESTAMP,
    commands_received INT DEFAULT 0,
    photos_taken INT DEFAULT 0,
    videos_recorded INT DEFAULT 0,
    distance_traveled FLOAT DEFAULT 0                   -- метров за сессию
);

-- Создаем индексы для быстрого поиска
CREATE INDEX idx_robots_name ON robots(robot_name);
CREATE INDEX idx_robots_online ON robots(is_online);
CREATE INDEX idx_locations_name ON locations(name);
CREATE INDEX idx_media_created ON media(created_at DESC);
CREATE INDEX idx_sessions_robot ON play_sessions(robot_id);
