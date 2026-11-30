-- =====================================================================
-- MOOVA Clinic · SQL INTEGRAL (web actual + esquema anterior)
-- =====================================================================
-- Base destino: moovaclinic_db (MariaDB 10.6+ / 11.x probado en 11.4.13).
-- Generado el 2026-11-23 a partir de main.py + auditoría de la BD en vivo.
--
-- ¿QUÉ HACE?
--   1) Crea (si faltan) las 14 tablas que usa HOY la web.
--   2) Crea (si faltan) las 18 tablas del esquema anterior y les agrega
--      columnas puente (terapia_id, especialista_id, cita_id, cita_web_id...).
--   3) Vincula los conceptos duplicados:
--        terapias  <-> especialidades <-> terapeutas <-> especialistas
--        terapias  <-> servicios
--        horarios  <-> horarios_medico / excepciones_horario
--        citas     <-> historial_citas <-> notas/notificaciones/pagos legacy
--   4) Sincroniza automáticamente las citas nuevas hacia historial_citas.
--   5) Deja VIEWS listas para consultar todo junto y un diagnóstico de huérfanos.
--
-- SEGURIDAD: NO contiene DROP TABLE ni borra filas. Es IDEMPOTENTE: se puede
-- volver a importar las veces que quieras. Sí recrea 6 triggers propios de
-- control de horarios y los de sincronización (todos con prefijo mc_/trg_int_).
--
-- IMPORTAR:
--   mysql -u TU_USUARIO -p moovaclinic_db < moova_integrado.sql
-- o phpMyAdmin -> Importar. No hace falta borrar la base primero.
--
-- NOTA: las contraseñas NO están aquí. La app sigue leyendo DB_HOST,
-- DB_PASSWORD, APISPERU_TOKEN, PAGOS_DEMO y PAGO_ADELANTO desde variables
-- de entorno (.env local / entorno del servidor), nunca desde este archivo.
-- =====================================================================

SET NAMES utf8mb4;
SET FOREIGN_KEY_CHECKS = 1;

-- ---------------------------------------------------------------------
-- 0. Utilidades internas (crear columnas/índices/FK sólo si no existen)
-- ---------------------------------------------------------------------
DROP PROCEDURE IF EXISTS `sp_int_col`;
DROP PROCEDURE IF EXISTS `sp_int_idx`;
DROP PROCEDURE IF EXISTS `sp_int_fk`;

DELIMITER $$
CREATE PROCEDURE `sp_int_col`(IN p_t VARCHAR(64), IN p_c VARCHAR(64), IN p_def VARCHAR(255))
BEGIN
  IF NOT EXISTS (SELECT 1 FROM information_schema.COLUMNS
                 WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = p_t AND COLUMN_NAME = p_c) THEN
    SET @s = CONCAT('ALTER TABLE `', p_t, '` ADD COLUMN `', p_c, '` ', p_def);
    PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;
  END IF;
END$$

CREATE PROCEDURE `sp_int_idx`(IN p_t VARCHAR(64), IN p_i VARCHAR(64), IN p_cols VARCHAR(255))
BEGIN
  IF NOT EXISTS (SELECT 1 FROM information_schema.STATISTICS
                 WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = p_t AND INDEX_NAME = p_i) THEN
    SET @s = CONCAT('ALTER TABLE `', p_t, '` ADD INDEX `', p_i, '` (', p_cols, ')');
    PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;
  END IF;
END$$

CREATE PROCEDURE `sp_int_fk`(IN p_t VARCHAR(64), IN p_n VARCHAR(64), IN p_c VARCHAR(64),
                             IN p_ref VARCHAR(64), IN p_refc VARCHAR(64))
BEGIN
  IF NOT EXISTS (SELECT 1 FROM information_schema.TABLE_CONSTRAINTS
                 WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = p_t
                   AND CONSTRAINT_NAME = p_n AND CONSTRAINT_TYPE = 'FOREIGN KEY') THEN
    SET @s = CONCAT('ALTER TABLE `', p_t, '` ADD CONSTRAINT `', p_n, '` FOREIGN KEY (`', p_c,
                    '`) REFERENCES `', p_ref, '` (`', p_refc,
                    '`) ON DELETE SET NULL ON UPDATE CASCADE');
    PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;
  END IF;
END$$

-- Normaliza nombres para comparar "Rehabilitacion" con "Rehabilitación", etc.
DROP FUNCTION IF EXISTS `fn_int_norm`$$
CREATE FUNCTION `fn_int_norm`(p VARCHAR(255)) RETURNS VARCHAR(255)
DETERMINISTIC NO SQL
BEGIN
  RETURN LOWER(TRIM(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(
         COALESCE(p, ''), 'á','a'), 'é','e'), 'í','i'), 'ó','o'), 'ú','u'), 'ñ','n'), 'ü','u')));
END$$
DELIMITER ;

-- =====================================================================
-- 1. ESQUEMA QUE USA LA WEB (creado sólo si falta; tus datos se respetan)
-- =====================================================================
CREATE TABLE IF NOT EXISTS `usuarios` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `nombre` VARCHAR(80) NOT NULL,
  `email` VARCHAR(255) NOT NULL,
  `pw` VARCHAR(255) NOT NULL COMMENT 'PBKDF2-SHA256: salt$hash (main.py: hp())',
  `rol` ENUM('admin','especialista','paciente') NOT NULL,
  `telefono` VARCHAR(20) DEFAULT NULL,
  `activo` TINYINT(1) NOT NULL DEFAULT 1,
  PRIMARY KEY (`id`), UNIQUE KEY `uq_usuarios_email` (`email`), KEY `idx_usuarios_rol` (`rol`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `sesiones` (
  `token` VARCHAR(64) NOT NULL, `usuario_id` INT NOT NULL,
  `creado` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`token`), KEY `idx_sesiones_creado` (`creado`),
  CONSTRAINT `fk_sesiones_usuario` FOREIGN KEY (`usuario_id`) REFERENCES `usuarios` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `terapias` (
  `id` INT NOT NULL AUTO_INCREMENT, `nombre` VARCHAR(120) NOT NULL, `descripcion` TEXT,
  `precio` DECIMAL(10,2) NOT NULL DEFAULT 60.00, `activo` TINYINT(1) NOT NULL DEFAULT 1,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `servicios` (
  `id` INT NOT NULL AUTO_INCREMENT, `nombre` VARCHAR(120) NOT NULL,
  `duracion_min` INT DEFAULT NULL, `activo` TINYINT(1) NOT NULL DEFAULT 1,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `especialistas` (
  `id` INT NOT NULL AUTO_INCREMENT, `usuario_id` INT NOT NULL, `terapia_id` INT NOT NULL,
  `cmp` VARCHAR(30) DEFAULT NULL, `bio` VARCHAR(400) DEFAULT NULL,
  PRIMARY KEY (`id`), UNIQUE KEY `uq_especialistas_usuario` (`usuario_id`),
  CONSTRAINT `fk_especialistas_usuario` FOREIGN KEY (`usuario_id`) REFERENCES `usuarios` (`id`),
  CONSTRAINT `fk_especialistas_terapia` FOREIGN KEY (`terapia_id`) REFERENCES `terapias` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `pacientes` (
  `id` INT NOT NULL AUTO_INCREMENT, `usuario_id` INT NOT NULL,
  `dni` VARCHAR(20) DEFAULT NULL, `nacimiento` DATE DEFAULT NULL, `direccion` VARCHAR(150) DEFAULT NULL,
  PRIMARY KEY (`id`), UNIQUE KEY `uq_pacientes_usuario` (`usuario_id`),
  CONSTRAINT `fk_pacientes_usuario` FOREIGN KEY (`usuario_id`) REFERENCES `usuarios` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `horarios` (
  `id` INT NOT NULL AUTO_INCREMENT, `especialista_id` INT NOT NULL, `dia` TINYINT NOT NULL COMMENT '0=Lunes..6=Domingo',
  `inicio` TIME NOT NULL, `fin` TIME NOT NULL, PRIMARY KEY (`id`),
  KEY `idx_horarios_esp_dia` (`especialista_id`,`dia`),
  CONSTRAINT `chk_horarios_dia` CHECK (`dia` BETWEEN 0 AND 6),
  CONSTRAINT `chk_horarios_orden` CHECK (`inicio` < `fin`),
  CONSTRAINT `fk_horarios_especialista` FOREIGN KEY (`especialista_id`) REFERENCES `especialistas` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `salas` (
  `id` INT NOT NULL AUTO_INCREMENT, `nombre` VARCHAR(80) NOT NULL,
  `tipo` VARCHAR(80) DEFAULT NULL, `activo` TINYINT(1) NOT NULL DEFAULT 1, PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `equipos` (
  `id` INT NOT NULL AUTO_INCREMENT, `nombre` VARCHAR(120) NOT NULL, `sala_id` INT DEFAULT NULL,
  `estado` ENUM('operativo','mantenimiento','fuera de servicio') NOT NULL DEFAULT 'operativo',
  `prox_mantenimiento` DATE DEFAULT NULL, PRIMARY KEY (`id`), KEY `idx_equipos_sala` (`sala_id`),
  CONSTRAINT `fk_equipos_sala` FOREIGN KEY (`sala_id`) REFERENCES `salas` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `citas` (
  `id` INT NOT NULL AUTO_INCREMENT, `paciente_id` INT NOT NULL, `especialista_id` INT NOT NULL,
  `sala_id` INT NOT NULL, `fecha` DATE NOT NULL, `hora` CHAR(5) NOT NULL COMMENT 'HH:MM',
  `motivo` VARCHAR(300) DEFAULT NULL,
  `estado` ENUM('pendiente','confirmada','atendida','cancelada','ausente') NOT NULL DEFAULT 'pendiente',
  PRIMARY KEY (`id`), KEY `idx_citas_fecha` (`fecha`), KEY `idx_citas_estado` (`estado`),
  KEY `idx_citas_paciente` (`paciente_id`), KEY `idx_citas_especialista` (`especialista_id`),
  CONSTRAINT `fk_citas_paciente` FOREIGN KEY (`paciente_id`) REFERENCES `pacientes` (`id`),
  CONSTRAINT `fk_citas_especialista` FOREIGN KEY (`especialista_id`) REFERENCES `especialistas` (`id`),
  CONSTRAINT `fk_citas_sala` FOREIGN KEY (`sala_id`) REFERENCES `salas` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `tratamientos` (
  `id` INT NOT NULL AUTO_INCREMENT, `paciente_id` INT NOT NULL, `especialista_id` INT NOT NULL,
  `diagnostico` VARCHAR(200) NOT NULL, `sesiones_total` INT NOT NULL,
  `estado` ENUM('activo','pausado','finalizado') NOT NULL DEFAULT 'activo',
  `indicaciones` TEXT, `inicio` DATE NOT NULL DEFAULT (CURRENT_DATE), PRIMARY KEY (`id`),
  CONSTRAINT `chk_tratamientos_sesiones` CHECK (`sesiones_total` BETWEEN 1 AND 100),
  CONSTRAINT `fk_tratamientos_paciente` FOREIGN KEY (`paciente_id`) REFERENCES `pacientes` (`id`),
  CONSTRAINT `fk_tratamientos_especialista` FOREIGN KEY (`especialista_id`) REFERENCES `especialistas` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `evaluaciones` (
  `id` INT NOT NULL AUTO_INCREMENT, `cita_id` INT DEFAULT NULL,
  `paciente_id` INT NOT NULL, `especialista_id` INT NOT NULL, `fecha` DATE NOT NULL,
  `evaluacion` TEXT, `observaciones` TEXT, `indicaciones` TEXT,
  `progreso` INT NOT NULL DEFAULT 0, PRIMARY KEY (`id`),
  UNIQUE KEY `uq_evaluaciones_cita` (`cita_id`),
  CONSTRAINT `chk_evaluaciones_progreso` CHECK (`progreso` BETWEEN 0 AND 100),
  CONSTRAINT `fk_evaluaciones_cita` FOREIGN KEY (`cita_id`) REFERENCES `citas` (`id`) ON DELETE SET NULL,
  CONSTRAINT `fk_evaluaciones_paciente` FOREIGN KEY (`paciente_id`) REFERENCES `pacientes` (`id`),
  CONSTRAINT `fk_evaluaciones_especialista` FOREIGN KEY (`especialista_id`) REFERENCES `especialistas` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `mensajes` (
  `id` INT NOT NULL AUTO_INCREMENT, `nombre` VARCHAR(80) DEFAULT NULL,
  `email` VARCHAR(255) DEFAULT NULL, `mensaje` TEXT,
  `creado` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `pagos` (
  `id` INT NOT NULL AUTO_INCREMENT, `cita_id` INT NOT NULL, `paciente_id` INT NOT NULL,
  `metodo` VARCHAR(20) NOT NULL, `monto` DECIMAL(10,2) NOT NULL,
  `referencia` VARCHAR(80) NOT NULL, `cobro_id` VARCHAR(120) DEFAULT NULL,
  `estado` ENUM('pendiente','pagado') NOT NULL DEFAULT 'pendiente',
  `transaccion_id` VARCHAR(120) DEFAULT NULL,
  `creado` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, `pagado_en` DATETIME DEFAULT NULL,
  PRIMARY KEY (`id`), UNIQUE KEY `uq_pagos_referencia` (`referencia`), KEY `idx_pagos_cita` (`cita_id`),
  CONSTRAINT `fk_pagos_cita` FOREIGN KEY (`cita_id`) REFERENCES `citas` (`id`),
  CONSTRAINT `fk_pagos_paciente` FOREIGN KEY (`paciente_id`) REFERENCES `pacientes` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Reglas de reserva (evitan que especialista / sala / paciente se crucen).
DELIMITER $$
DROP TRIGGER IF EXISTS `mc_bi_cita_esp`$$
CREATE TRIGGER `mc_bi_cita_esp` BEFORE INSERT ON `citas` FOR EACH ROW
BEGIN
  IF NEW.estado <> 'cancelada' AND EXISTS (SELECT 1 FROM `citas` t
     WHERE t.especialista_id=NEW.especialista_id AND t.fecha=NEW.fecha AND t.hora=NEW.hora
       AND t.estado <> 'cancelada') THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Horario ya reservado';
  END IF;
END$$
DROP TRIGGER IF EXISTS `mc_bu_cita_esp`$$
CREATE TRIGGER `mc_bu_cita_esp` BEFORE UPDATE ON `citas` FOR EACH ROW
BEGIN
  IF NEW.estado <> 'cancelada' AND EXISTS (SELECT 1 FROM `citas` t
     WHERE t.especialista_id=NEW.especialista_id AND t.fecha=NEW.fecha AND t.hora=NEW.hora
       AND t.estado <> 'cancelada' AND t.id <> NEW.id) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Horario ya reservado';
  END IF;
END$$
DROP TRIGGER IF EXISTS `mc_bi_cita_sala`$$
CREATE TRIGGER `mc_bi_cita_sala` BEFORE INSERT ON `citas` FOR EACH ROW
BEGIN
  IF NEW.estado <> 'cancelada' AND EXISTS (SELECT 1 FROM `citas` t
     WHERE t.sala_id=NEW.sala_id AND t.fecha=NEW.fecha AND t.hora=NEW.hora
       AND t.estado <> 'cancelada') THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Horario ya reservado';
  END IF;
END$$
DROP TRIGGER IF EXISTS `mc_bu_cita_sala`$$
CREATE TRIGGER `mc_bu_cita_sala` BEFORE UPDATE ON `citas` FOR EACH ROW
BEGIN
  IF NEW.estado <> 'cancelada' AND EXISTS (SELECT 1 FROM `citas` t
     WHERE t.sala_id=NEW.sala_id AND t.fecha=NEW.fecha AND t.hora=NEW.hora
       AND t.estado <> 'cancelada' AND t.id <> NEW.id) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Horario ya reservado';
  END IF;
END$$
DROP TRIGGER IF EXISTS `mc_bi_cita_pac`$$
CREATE TRIGGER `mc_bi_cita_pac` BEFORE INSERT ON `citas` FOR EACH ROW
BEGIN
  IF NEW.estado <> 'cancelada' AND EXISTS (SELECT 1 FROM `citas` t
     WHERE t.paciente_id=NEW.paciente_id AND t.fecha=NEW.fecha AND t.hora=NEW.hora
       AND t.estado <> 'cancelada') THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Horario ya reservado';
  END IF;
END$$
DROP TRIGGER IF EXISTS `mc_bu_cita_pac`$$
CREATE TRIGGER `mc_bu_cita_pac` BEFORE UPDATE ON `citas` FOR EACH ROW
BEGIN
  IF NEW.estado <> 'cancelada' AND EXISTS (SELECT 1 FROM `citas` t
     WHERE t.paciente_id=NEW.paciente_id AND t.fecha=NEW.fecha AND t.hora=NEW.hora
       AND t.estado <> 'cancelada' AND t.id <> NEW.id) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Horario ya reservado';
  END IF;
END$$
DELIMITER ;

-- =====================================================================
-- 2. ESQUEMA ANTERIOR (tablas que ya existen en tu BD). columnas puente
--    se agregan con sp_int_col para no perder ni una fila.
-- =====================================================================
CREATE TABLE IF NOT EXISTS `roles` (
  `id` INT NOT NULL AUTO_INCREMENT, `nombre` VARCHAR(50) NOT NULL, `activo` TINYINT(1) DEFAULT 1, PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `configuracion` (
  `clave` VARCHAR(50) NOT NULL, `valor` VARCHAR(255) DEFAULT NULL, PRIMARY KEY (`clave`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `especialidades` (
  `id` INT NOT NULL AUTO_INCREMENT, `nombre` VARCHAR(100) NOT NULL, `activa` TINYINT(1) DEFAULT 1,
  `terapia_id` INT DEFAULT NULL, PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `terapeutas` (
  `id` INT NOT NULL AUTO_INCREMENT, `usuario_id` INT NOT NULL, `especialidad_id` INT NOT NULL,
  `precio` DECIMAL(10,2) DEFAULT NULL, `activo` TINYINT(1) DEFAULT 1,
  `especialista_id` INT DEFAULT NULL, `terapia_id` INT DEFAULT NULL, PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `horarios_medico` (
  `id` INT NOT NULL AUTO_INCREMENT, `terapeuta_id` INT NOT NULL, `dia_semana` INT NOT NULL,
  `hora_inicio` TIME NOT NULL, `hora_fin` TIME NOT NULL, `duracion_min` INT DEFAULT NULL,
  `activo` TINYINT(1) DEFAULT 1, `especialista_id` INT DEFAULT NULL,
  `horario_id` INT DEFAULT NULL, PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `excepciones_horario` (
  `id` INT NOT NULL AUTO_INCREMENT, `terapeuta_id` INT NOT NULL, `fecha` DATE NOT NULL,
  `motivo` VARCHAR(255) DEFAULT NULL, `disponible` TINYINT(1) DEFAULT 1,
  `especialista_id` INT DEFAULT NULL, PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `historial_citas` (
  `id` INT NOT NULL AUTO_INCREMENT, `paciente_id` INT NOT NULL, `terapeuta_id` INT NOT NULL,
  `servicio_id` INT DEFAULT NULL, `fecha_cita` DATETIME NOT NULL, `hora_cita` TIME DEFAULT NULL,
  `estado` VARCHAR(20) NOT NULL, `descripcion` TEXT,
  `cita_id` INT DEFAULT NULL, `especialista_id` INT DEFAULT NULL, `terapia_id` INT DEFAULT NULL,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `notas_clinicas` (
  `id` INT NOT NULL AUTO_INCREMENT, `cita_id` INT NOT NULL, `paciente_id` INT DEFAULT NULL,
  `terapeuta_id` INT DEFAULT NULL, `nota` TEXT, `diagnostico` TEXT,
  `fecha_creacion` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `especialista_id` INT DEFAULT NULL, `cita_web_id` INT DEFAULT NULL, PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `notificaciones` (
  `id` INT NOT NULL AUTO_INCREMENT, `paciente_id` INT NOT NULL, `cita_id` INT DEFAULT NULL,
  `canal` ENUM('sms','whatsapp','email') NOT NULL, `tipo` VARCHAR(50) NOT NULL,
  `enviado_en` DATETIME DEFAULT NULL, `estado` ENUM('enviado','fallido','pendiente') NOT NULL,
  `cita_web_id` INT DEFAULT NULL, PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `evaluaciones_iniciales` (
  `id` INT NOT NULL AUTO_INCREMENT, `paciente_id` INT NOT NULL, `terapeuta_id` INT NOT NULL,
  `motivo_consulta` TEXT, `escala_dolor_eva` INT DEFAULT NULL, `rango_movimiento` TEXT,
  `objetivos_terapeuticos` TEXT, `fecha_creacion` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `especialista_id` INT DEFAULT NULL, PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `pagos_legacy` (
  `id` INT NOT NULL AUTO_INCREMENT, `cita_id` INT NOT NULL, `paciente_id` INT DEFAULT NULL,
  `monto` DECIMAL(10,2) NOT NULL, `metodo_pago` VARCHAR(20) DEFAULT NULL,
  `estado_pago` VARCHAR(20) NOT NULL, `fecha_pago` DATETIME DEFAULT NULL,
  `referencia` VARCHAR(100) DEFAULT NULL, `transaccion_id` VARCHAR(100) DEFAULT NULL,
  `datos_respuesta` TEXT, `notas` VARCHAR(255) DEFAULT NULL, `verificado_en` DATETIME DEFAULT NULL,
  `verificado_por` INT DEFAULT NULL, `cita_web_id` INT DEFAULT NULL, PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `paquetes_sesiones` (
  `id` INT NOT NULL AUTO_INCREMENT, `paciente_id` INT NOT NULL, `servicio_id` INT NOT NULL,
  `total_sesiones` INT NOT NULL, `sesiones_usadas` INT NOT NULL DEFAULT 0,
  `fecha_compra` DATE NOT NULL, `fecha_vencimiento` DATE DEFAULT NULL,
  `estado` VARCHAR(20) NOT NULL, `terapia_id` INT DEFAULT NULL, PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `paquete_sesiones_uso` (
  `id` INT NOT NULL AUTO_INCREMENT, `paquete_id` INT NOT NULL, `cita_id` INT NOT NULL,
  `fecha_uso` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `cita_web_id` INT DEFAULT NULL, PRIMARY KEY (`id`), UNIQUE KEY `uq_uso_cita` (`cita_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `rehabilitaciones` (
  `id` INT NOT NULL AUTO_INCREMENT, `paciente_id` INT NOT NULL, `numero_cita` INT NOT NULL,
  `numero_expediente` VARCHAR(50) DEFAULT NULL, `cama_cubiculo` VARCHAR(50) DEFAULT NULL,
  `dni` VARCHAR(20) NOT NULL, `nombres` VARCHAR(200) DEFAULT NULL, `apellidos` VARCHAR(200) DEFAULT NULL,
  `edad` INT DEFAULT NULL, `sexo` VARCHAR(10) DEFAULT NULL, `fecha_nacimiento` DATE DEFAULT NULL,
  `domicilio` VARCHAR(255) DEFAULT NULL, `telefono` VARCHAR(20) DEFAULT NULL, `email` VARCHAR(120) DEFAULT NULL,
  `deporte` VARCHAR(150) DEFAULT NULL, `posicion` VARCHAR(100) DEFAULT NULL,
  `antiguedad_practica` VARCHAR(50) DEFAULT NULL, `nivel_competitivo` VARCHAR(50) DEFAULT NULL,
  `motivo_consulta` TEXT, `diagnostico_medico` TEXT, `mecanismo_lesion` TEXT,
  `tratamientos_previos` TEXT, `peso` DECIMAL(5,2) DEFAULT NULL, `talla` DECIMAL(5,2) DEFAULT NULL,
  `antecedentes` TEXT, `examen_fisico` TEXT, `fecha_cita` DATE NOT NULL,
  `hora_ingreso` TIME DEFAULT NULL, `hora_salida` TIME DEFAULT NULL, `motivo_diagnostico` TEXT,
  `area_tipo` VARCHAR(150) DEFAULT NULL, `profesional` VARCHAR(200) DEFAULT NULL,
  `observaciones` TEXT, `tratamiento` TEXT, `evolucion` TEXT, `estado` VARCHAR(50) NOT NULL,
  `proxima_cita` DATE DEFAULT NULL, `fecha_registro` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `registrado_por` INT DEFAULT NULL,
  `cita_id` INT DEFAULT NULL, `especialista_id` INT DEFAULT NULL, `terapia_id` INT DEFAULT NULL,
  PRIMARY KEY (`id`), UNIQUE KEY `uq_rehab_paciente_cita` (`paciente_id`,`numero_cita`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `consentimientos` (
  `id` INT NOT NULL AUTO_INCREMENT, `paciente_id` INT NOT NULL, `tipo` VARCHAR(50) NOT NULL,
  `texto_version` VARCHAR(50) DEFAULT NULL, `ip_origen` VARCHAR(45) DEFAULT NULL,
  `aceptado_en` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `opiniones` (
  `id` INT NOT NULL AUTO_INCREMENT, `calificacion` INT NOT NULL, `visible` TINYINT(1) DEFAULT 1,
  `comentario` TEXT NULL, `paciente_id` INT DEFAULT NULL, `cita_id` INT DEFAULT NULL,
  `creado` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `otp_verificaciones` (
  `id` INT NOT NULL AUTO_INCREMENT, `dni` VARCHAR(20) NOT NULL, `codigo` VARCHAR(10) NOT NULL,
  `accion` VARCHAR(20) NOT NULL, `expira_en` DATETIME NOT NULL,
  `creado_en` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, `intentos` INT NOT NULL DEFAULT 0,
  `usado` TINYINT(1) DEFAULT 0, `usuario_id` INT DEFAULT NULL, PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `logs_auditoria` (
  `id` INT NOT NULL AUTO_INCREMENT, `usuario_id` INT DEFAULT NULL, `accion` VARCHAR(100) NOT NULL,
  `tabla_afectada` VARCHAR(50) DEFAULT NULL, `registro_id` INT DEFAULT NULL,
  `detalle` TEXT, `ip_origen` VARCHAR(45) DEFAULT NULL,
  `creado_en` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Columnas puente en tablas que ya existían (no se tocan las originales).
CALL sp_int_col('servicios','terapia_id','INT NULL');
CALL sp_int_col('especialidades','terapia_id','INT NULL');
CALL sp_int_col('terapeutas','especialista_id','INT NULL');
CALL sp_int_col('terapeutas','terapia_id','INT NULL');
CALL sp_int_col('horarios_medico','especialista_id','INT NULL');
CALL sp_int_col('horarios_medico','horario_id','INT NULL');
CALL sp_int_col('excepciones_horario','especialista_id','INT NULL');
CALL sp_int_col('historial_citas','cita_id','INT NULL');
CALL sp_int_col('historial_citas','especialista_id','INT NULL');
CALL sp_int_col('historial_citas','terapia_id','INT NULL');
CALL sp_int_col('notas_clinicas','especialista_id','INT NULL');
CALL sp_int_col('notas_clinicas','cita_web_id','INT NULL');
CALL sp_int_col('notificaciones','cita_web_id','INT NULL');
CALL sp_int_col('evaluaciones_iniciales','especialista_id','INT NULL');
CALL sp_int_col('pagos_legacy','cita_web_id','INT NULL');
CALL sp_int_col('paquetes_sesiones','terapia_id','INT NULL');
CALL sp_int_col('paquete_sesiones_uso','cita_web_id','INT NULL');
CALL sp_int_col('rehabilitaciones','cita_id','INT NULL');
CALL sp_int_col('rehabilitaciones','especialista_id','INT NULL');
CALL sp_int_col('rehabilitaciones','terapia_id','INT NULL');
CALL sp_int_col('opiniones','comentario','TEXT NULL');
CALL sp_int_col('opiniones','paciente_id','INT NULL');
CALL sp_int_col('opiniones','cita_id','INT NULL');
CALL sp_int_col('opiniones','creado','DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP');
CALL sp_int_col('otp_verificaciones','usuario_id','INT NULL');

-- Llaves foráneas de los puentes (ON DELETE SET NULL: al borrar, no se pierde historia).
CALL sp_int_fk('servicios','fk_int_servicios_terapia','terapia_id','terapias','id');
CALL sp_int_fk('especialidades','fk_int_especialidades_terapia','terapia_id','terapias','id');
CALL sp_int_fk('terapeutas','fk_int_terapeutas_esp','especialista_id','especialistas','id');
CALL sp_int_fk('terapeutas','fk_int_terapeutas_terapia','terapia_id','terapias','id');
CALL sp_int_fk('horarios_medico','fk_int_hm_esp','especialista_id','especialistas','id');
CALL sp_int_fk('horarios_medico','fk_int_hm_horario','horario_id','horarios','id');
CALL sp_int_fk('excepciones_horario','fk_int_exc_esp','especialista_id','especialistas','id');
CALL sp_int_fk('historial_citas','fk_int_hc_cita','cita_id','citas','id');
CALL sp_int_fk('historial_citas','fk_int_hc_esp','especialista_id','especialistas','id');
CALL sp_int_fk('historial_citas','fk_int_hc_terapia','terapia_id','terapias','id');
CALL sp_int_fk('notas_clinicas','fk_int_nc_esp','especialista_id','especialistas','id');
CALL sp_int_fk('notas_clinicas','fk_int_nc_cita_web','cita_web_id','citas','id');
CALL sp_int_fk('notas_clinicas','fk_int_nc_pac','paciente_id','pacientes','id');
CALL sp_int_fk('notas_clinicas','fk_int_nc_ter','terapeuta_id','terapeutas','id');
CALL sp_int_fk('notificaciones','fk_int_not_cita_web','cita_web_id','citas','id');
CALL sp_int_fk('evaluaciones_iniciales','fk_int_ev_esp','especialista_id','especialistas','id');
CALL sp_int_fk('pagos_legacy','fk_int_pg_cita_web','cita_web_id','citas','id');
CALL sp_int_fk('paquetes_sesiones','fk_int_pq_terapia','terapia_id','terapias','id');
CALL sp_int_fk('paquete_sesiones_uso','fk_int_uso_cita_web','cita_web_id','citas','id');
CALL sp_int_fk('rehabilitaciones','fk_int_rehab_cita','cita_id','citas','id');
CALL sp_int_fk('rehabilitaciones','fk_int_rehab_esp','especialista_id','especialistas','id');
CALL sp_int_fk('rehabilitaciones','fk_int_rehab_terapia','terapia_id','terapias','id');
CALL sp_int_fk('opiniones','fk_int_op_pac','paciente_id','pacientes','id');
CALL sp_int_fk('opiniones','fk_int_op_cita','cita_id','citas','id');
CALL sp_int_fk('otp_verificaciones','fk_int_otp_usuario','usuario_id','usuarios','id');

CALL sp_int_idx('historial_citas','idx_int_hc_cita',"`cita_id`,`fecha_cita`");
CALL sp_int_idx('notas_clinicas','idx_int_nc_cita_web',"`cita_web_id`");
CALL sp_int_idx('notificaciones','idx_int_not_cita_web',"`cita_web_id`");
CALL sp_int_idx('pagos_legacy','idx_int_pg_cita_web',"`cita_web_id`");
CALL sp_int_idx('rehabilitaciones','idx_int_rehab_cita',"`cita_id`");

-- =====================================================================
-- 3. CATÁLOGOS BASE (sólo los que falten)
-- =====================================================================
INSERT INTO `roles` (`nombre`,`activo`) SELECT 'admin',1
  WHERE NOT EXISTS (SELECT 1 FROM `roles` WHERE fn_int_norm(nombre)='admin');
INSERT INTO `roles` (`nombre`,`activo`) SELECT 'especialista',1
  WHERE NOT EXISTS (SELECT 1 FROM `roles` WHERE fn_int_norm(nombre)='especialista');
INSERT INTO `roles` (`nombre`,`activo`) SELECT 'paciente',1
  WHERE NOT EXISTS (SELECT 1 FROM `roles` WHERE fn_int_norm(nombre)='paciente');

INSERT INTO `configuracion` (`clave`,`valor`) SELECT 'anio_inicio','2022'
  WHERE NOT EXISTS (SELECT 1 FROM `configuracion` WHERE clave='anio_inicio');
INSERT INTO `configuracion` (`clave`,`valor`) SELECT 'moneda','PEN'
  WHERE NOT EXISTS (SELECT 1 FROM `configuracion` WHERE clave='moneda');
INSERT INTO `configuracion` (`clave`,`valor`) SELECT 'pagos_demo','1'
  WHERE NOT EXISTS (SELECT 1 FROM `configuracion` WHERE clave='pagos_demo');
INSERT INTO `configuracion` (`clave`,`valor`) SELECT 'pago_adelanto','0.5'
  WHERE NOT EXISTS (SELECT 1 FROM `configuracion` WHERE clave='pago_adelanto');
INSERT INTO `configuracion` (`clave`,`valor`) SELECT 'direccion_clinica','Huancayo, Perú'
  WHERE NOT EXISTS (SELECT 1 FROM `configuracion` WHERE clave='direccion_clinica');

-- Completar catálogos: si una terapia no tiene aún especialidad/servicio
-- equivalente (por ejemplo "Rehabilitación" no estaba en servicios), se crea.
INSERT INTO `especialidades` (`nombre`,`activa`,`terapia_id`)
SELECT t.nombre, t.activo, t.id FROM `terapias` t
 WHERE NOT EXISTS (SELECT 1 FROM `especialidades` e
                    WHERE e.terapia_id=t.id OR fn_int_norm(e.nombre)=fn_int_norm(t.nombre));

INSERT INTO `servicios` (`nombre`,`duracion_min`,`activo`,`terapia_id`)
SELECT t.nombre,
       CASE WHEN LOCATE('45', COALESCE(t.descripcion,''))>0 THEN 45
            WHEN LOCATE('30', COALESCE(t.descripcion,''))>0 THEN 30 ELSE 60 END,
       t.activo, t.id
  FROM `terapias` t
 WHERE NOT EXISTS (SELECT 1 FROM `servicios` s
                    WHERE s.terapia_id=t.id OR fn_int_norm(s.nombre)=fn_int_norm(t.nombre));

-- =====================================================================
-- 4. VINCULACIÓN DE CATÁLOGOS DUPLICADOS
-- =====================================================================
UPDATE `terapias` t JOIN `especialidades` e ON e.terapia_id IS NULL
   AND fn_int_norm(e.nombre) = fn_int_norm(t.nombre) SET e.terapia_id = t.id;
UPDATE `terapias` t JOIN `servicios` s ON s.terapia_id IS NULL
   AND fn_int_norm(s.nombre) = fn_int_norm(t.nombre) SET s.terapia_id = t.id;

-- Crear el terapeuta que le falta a cada especialista de la web (user 4 y 5).
INSERT INTO `terapeutas` (`usuario_id`,`especialidad_id`,`precio`,`activo`,`especialista_id`,`terapia_id`)
SELECT e.usuario_id,
       COALESCE((SELECT es.id FROM `especialidades` es WHERE es.terapia_id=e.terapia_id ORDER BY es.id LIMIT 1),
                (SELECT MIN(id) FROM `especialidades`)),
       t.precio, 1, e.id, e.terapia_id
  FROM `especialistas` e JOIN `terapias` t ON t.id=e.terapia_id
 WHERE NOT EXISTS (SELECT 1 FROM `terapeutas` x WHERE x.usuario_id=e.usuario_id)
   AND EXISTS (SELECT 1 FROM `especialidades`);

-- La web manda: el terapeuta hereda la terapia del especialista (así se corrige
-- la diferencia histórica del usuario 3: Masoterapia vs Rehabilitación).
UPDATE `terapeutas` tr JOIN `especialistas` e ON e.id=tr.especialista_id
   SET tr.terapia_id = e.terapia_id;
UPDATE `terapeutas` tr JOIN `especialistas` e ON e.usuario_id=tr.usuario_id
   SET tr.especialista_id = COALESCE(tr.especialista_id, e.id);
UPDATE `servicios` s JOIN `terapias` t ON t.id=s.terapia_id SET s.terapia_id=t.id;
UPDATE `paquetes_sesiones` pq JOIN `servicios` s ON s.id=pq.servicio_id SET pq.terapia_id=s.terapia_id;
UPDATE `horarios_medico` hm JOIN `terapeutas` tr ON tr.id=hm.terapeuta_id
   SET hm.especialista_id=tr.especialista_id;
UPDATE `excepciones_horario` ex JOIN `terapeutas` tr ON tr.id=ex.terapeuta_id
   SET ex.especialista_id=tr.especialista_id;
UPDATE `evaluaciones_iniciales` ev JOIN `terapeutas` tr ON tr.id=ev.terapeuta_id
   SET ev.especialista_id=tr.especialista_id;
-- DNI puede tener collations distintas según la tabla: se normaliza a texto.
UPDATE `otp_verificaciones` o JOIN `pacientes` p ON fn_int_norm(p.dni)=fn_int_norm(o.dni)
   SET o.usuario_id=p.usuario_id WHERE o.usuario_id IS NULL;

-- =====================================================================
-- 5. PUENTE CITAS -> HISTORIAL_CITAS (tabla que estaba vacía)
--    Se llena desde la web y se mantiene sola con triggers.
-- =====================================================================
INSERT INTO `historial_citas`
  (`paciente_id`,`terapeuta_id`,`servicio_id`,`fecha_cita`,`hora_cita`,`estado`,`descripcion`,
   `cita_id`,`especialista_id`,`terapia_id`)
SELECT c.paciente_id,
       COALESCE((SELECT tr.id FROM `terapeutas` tr JOIN `especialistas` e ON e.usuario_id=tr.usuario_id
                  WHERE e.id=c.especialista_id ORDER BY tr.id LIMIT 1),
                (SELECT MIN(id) FROM `terapeutas`)),
       (SELECT sv.id FROM `servicios` sv WHERE sv.terapia_id=e.terapia_id AND sv.activo=1 ORDER BY sv.id LIMIT 1),
       CONCAT(c.fecha,' ',c.hora), c.hora,
       CASE c.estado WHEN 'atendida' THEN 'completada' ELSE c.estado END,
       c.motivo, c.id, c.especialista_id, e.terapia_id
  FROM `citas` c JOIN `especialistas` e ON e.id=c.especialista_id
 WHERE NOT EXISTS (SELECT 1 FROM `historial_citas` h WHERE h.cita_id=c.id)
   AND EXISTS (SELECT 1 FROM `terapeutas`);

-- Los módulos legacy que apuntaban al historial vacío ahora también tienen
-- su cita web directa (cita_web_id).
UPDATE `notas_clinicas` nc JOIN `historial_citas` h ON h.id=nc.cita_id
   SET nc.cita_web_id=h.cita_id,
       nc.especialista_id=COALESCE(nc.especialista_id,h.especialista_id),
       nc.paciente_id=COALESCE(nc.paciente_id,h.paciente_id),
       nc.terapeuta_id=COALESCE(nc.terapeuta_id,h.terapeuta_id)
 WHERE nc.cita_web_id IS NULL;
UPDATE `notificaciones` n JOIN `historial_citas` h ON h.id=n.cita_id
   SET n.cita_web_id=h.cita_id WHERE n.cita_web_id IS NULL;
UPDATE `pagos_legacy` pg JOIN `historial_citas` h ON h.id=pg.cita_id
   SET pg.cita_web_id=h.cita_id, pg.paciente_id=COALESCE(pg.paciente_id,h.paciente_id)
 WHERE pg.cita_web_id IS NULL;
UPDATE `paquete_sesiones_uso` u JOIN `historial_citas` h ON h.id=u.cita_id
   SET u.cita_web_id=h.cita_id WHERE u.cita_web_id IS NULL;
UPDATE `rehabilitaciones` r JOIN `citas` c ON c.id=r.numero_cita
   SET r.cita_id=c.id,
       r.especialista_id=c.especialista_id,
       r.terapia_id=(SELECT e.terapia_id FROM `especialistas` e WHERE e.id=c.especialista_id)
 WHERE r.cita_id IS NULL;

-- =====================================================================
-- 6. TRIGGERS DE SINCRONIZACIÓN (para que lo nuevo no quede desconectado)
-- =====================================================================
DELIMITER $$

-- Catálogo: una terapia nueva crea su especialidad y servicio equivalentes.
DROP TRIGGER IF EXISTS `trg_int_terapias_catalogo_ai`$$
CREATE TRIGGER `trg_int_terapias_catalogo_ai` AFTER INSERT ON `terapias` FOR EACH ROW
BEGIN
  IF NOT EXISTS (SELECT 1 FROM `especialidades` WHERE fn_int_norm(nombre)=fn_int_norm(NEW.nombre)) THEN
    INSERT INTO `especialidades` (`nombre`,`activa`,`terapia_id`) VALUES (NEW.nombre,NEW.activo,NEW.id);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM `servicios` WHERE fn_int_norm(nombre)=fn_int_norm(NEW.nombre)) THEN
    INSERT INTO `servicios` (`nombre`,`duracion_min`,`activo`,`terapia_id`)
    VALUES (NEW.nombre,
            CASE WHEN LOCATE('45', COALESCE(NEW.descripcion,''))>0 THEN 45
                 WHEN LOCATE('30', COALESCE(NEW.descripcion,''))>0 THEN 30 ELSE NULL END,
            NEW.activo, NEW.id);
  END IF;
END$$

-- Un especialista nuevo también existe como terapeuta en el modelo anterior.
DROP TRIGGER IF EXISTS `trg_int_especialistas_terapeuta_ai`$$
CREATE TRIGGER `trg_int_especialistas_terapeuta_ai` AFTER INSERT ON `especialistas` FOR EACH ROW
BEGIN
  DECLARE v_esp INT DEFAULT NULL;
  IF NOT EXISTS (SELECT 1 FROM `terapeutas` WHERE usuario_id=NEW.usuario_id) THEN
    SET v_esp = (SELECT id FROM `especialidades` WHERE terapia_id=NEW.terapia_id ORDER BY id LIMIT 1);
    IF v_esp IS NULL THEN SET v_esp = (SELECT MIN(id) FROM `especialidades`); END IF;
    IF v_esp IS NOT NULL THEN
      INSERT INTO `terapeutas` (`usuario_id`,`especialidad_id`,`precio`,`activo`,`especialista_id`,`terapia_id`)
      VALUES (NEW.usuario_id, v_esp,
              (SELECT precio FROM `terapias` WHERE id=NEW.terapia_id), 1, NEW.id, NEW.terapia_id);
    END IF;
  END IF;
END$$

DROP TRIGGER IF EXISTS `trg_int_servicios_terapia_bi`$$
CREATE TRIGGER `trg_int_servicios_terapia_bi` BEFORE INSERT ON `servicios` FOR EACH ROW
BEGIN
  IF NEW.terapia_id IS NULL THEN
    SET NEW.terapia_id = (SELECT id FROM `terapias` WHERE fn_int_norm(nombre)=fn_int_norm(NEW.nombre) ORDER BY id LIMIT 1);
  END IF;
END$$
DROP TRIGGER IF EXISTS `trg_int_servicios_terapia_bu`$$
CREATE TRIGGER `trg_int_servicios_terapia_bu` BEFORE UPDATE ON `servicios` FOR EACH ROW
BEGIN
  IF NEW.terapia_id IS NULL THEN
    SET NEW.terapia_id = (SELECT id FROM `terapias` WHERE fn_int_norm(nombre)=fn_int_norm(NEW.nombre) ORDER BY id LIMIT 1);
  END IF;
END$$

DROP TRIGGER IF EXISTS `trg_int_especialidades_terapia_bi`$$
CREATE TRIGGER `trg_int_especialidades_terapia_bi` BEFORE INSERT ON `especialidades` FOR EACH ROW
BEGIN
  IF NEW.terapia_id IS NULL THEN
    SET NEW.terapia_id = (SELECT id FROM `terapias` WHERE fn_int_norm(nombre)=fn_int_norm(NEW.nombre) ORDER BY id LIMIT 1);
  END IF;
END$$
DROP TRIGGER IF EXISTS `trg_int_especialidades_terapia_bu`$$
CREATE TRIGGER `trg_int_especialidades_terapia_bu` BEFORE UPDATE ON `especialidades` FOR EACH ROW
BEGIN
  IF NEW.terapia_id IS NULL THEN
    SET NEW.terapia_id = (SELECT id FROM `terapias` WHERE fn_int_norm(nombre)=fn_int_norm(NEW.nombre) ORDER BY id LIMIT 1);
  END IF;
END$$

DROP TRIGGER IF EXISTS `trg_int_terapeutas_esp_bi`$$
CREATE TRIGGER `trg_int_terapeutas_esp_bi` BEFORE INSERT ON `terapeutas` FOR EACH ROW
BEGIN
  IF NEW.especialista_id IS NULL THEN
    SET NEW.especialista_id = (SELECT id FROM `especialistas` WHERE usuario_id=NEW.usuario_id ORDER BY id LIMIT 1);
  END IF;
  IF NEW.terapia_id IS NULL THEN
    SET NEW.terapia_id = (SELECT terapia_id FROM `especialistas` WHERE id=NEW.especialista_id);
  END IF;
END$$
DROP TRIGGER IF EXISTS `trg_int_terapeutas_esp_bu`$$
CREATE TRIGGER `trg_int_terapeutas_esp_bu` BEFORE UPDATE ON `terapeutas` FOR EACH ROW
BEGIN
  IF NEW.especialista_id IS NULL THEN
    SET NEW.especialista_id = (SELECT id FROM `especialistas` WHERE usuario_id=NEW.usuario_id ORDER BY id LIMIT 1);
  END IF;
END$$

-- Cita nueva -> historial legacy (si no hay terapeuta, se omite en vez de fallar).
DROP TRIGGER IF EXISTS `trg_int_citas_historial_ai`$$
CREATE TRIGGER `trg_int_citas_historial_ai` AFTER INSERT ON `citas` FOR EACH ROW
BEGIN
  DECLARE v_ter INT DEFAULT NULL;
  SELECT tr.id INTO v_ter FROM `terapeutas` tr JOIN `especialistas` e ON e.usuario_id=tr.usuario_id
   WHERE e.id=NEW.especialista_id ORDER BY tr.id LIMIT 1;
  IF v_ter IS NULL THEN SET v_ter = (SELECT MIN(id) FROM `terapeutas`); END IF;
  IF v_ter IS NOT NULL THEN
    INSERT INTO `historial_citas`
      (`paciente_id`,`terapeuta_id`,`servicio_id`,`fecha_cita`,`hora_cita`,`estado`,`descripcion`,
       `cita_id`,`especialista_id`,`terapia_id`)
    VALUES
      (NEW.paciente_id, v_ter,
       (SELECT s.id FROM `servicios` s JOIN `especialistas` e ON e.terapia_id=s.terapia_id
         WHERE e.id=NEW.especialista_id AND s.activo=1 ORDER BY s.id LIMIT 1),
       CONCAT(NEW.fecha,' ',NEW.hora), NEW.hora,
       CASE NEW.estado WHEN 'atendida' THEN 'completada' ELSE NEW.estado END,
       NEW.motivo, NEW.id, NEW.especialista_id,
       (SELECT terapia_id FROM `especialistas` WHERE id=NEW.especialista_id));
  END IF;
END$$

DROP TRIGGER IF EXISTS `trg_int_citas_historial_au`$$
CREATE TRIGGER `trg_int_citas_historial_au` AFTER UPDATE ON `citas` FOR EACH ROW
BEGIN
  UPDATE `historial_citas` h SET
         h.fecha_cita = CONCAT(NEW.fecha,' ',NEW.hora),
         h.hora_cita = NEW.hora,
         h.estado = CASE NEW.estado WHEN 'atendida' THEN 'completada' ELSE NEW.estado END,
         h.descripcion = NEW.motivo,
         h.especialista_id = NEW.especialista_id
   WHERE h.cita_id = NEW.id;
END$$

DELIMITER ;

-- =====================================================================
-- 7. VISTAS INTEGRADAS (consulta todo sin duplicar datos)
-- =====================================================================
CREATE OR REPLACE VIEW `v_int_pacientes` AS
SELECT p.id paciente_id, u.id usuario_id, u.nombre, u.email, u.telefono, u.activo,
       p.dni, p.nacimiento, p.direccion,
       (SELECT COUNT(*) FROM `citas` c WHERE c.paciente_id=p.id) total_citas,
       (SELECT COUNT(*) FROM `tratamientos` t WHERE t.paciente_id=p.id) total_tratamientos,
       (SELECT MAX(c.fecha) FROM `citas` c WHERE c.paciente_id=p.id) ultima_cita
  FROM `pacientes` p JOIN `usuarios` u ON u.id=p.usuario_id;

CREATE OR REPLACE VIEW `v_int_especialistas` AS
SELECT e.id especialista_id, u.id usuario_id, u.nombre, u.email, u.telefono, u.activo,
       e.cmp, e.bio, t.id terapia_id, t.nombre terapia, t.precio,
       tr.id terapeuta_id, es.id especialidad_id, es.nombre especialidad,
       (SELECT COUNT(*) FROM `horarios` h WHERE h.especialista_id=e.id) bloques_horario,
       (SELECT COUNT(*) FROM `citas` c WHERE c.especialista_id=e.id) total_citas
  FROM `especialistas` e
  JOIN `usuarios` u ON u.id=e.usuario_id
  JOIN `terapias` t ON t.id=e.terapia_id
  LEFT JOIN `terapeutas` tr ON tr.especialista_id=e.id
  LEFT JOIN `especialidades` es ON es.id=tr.especialidad_id;

CREATE OR REPLACE VIEW `v_int_citas` AS
SELECT c.id cita_id, c.fecha, c.hora, c.estado, c.motivo,
       p.id paciente_id, up.nombre paciente, up.email paciente_email, p.dni,
       e.id especialista_id, ue.nombre especialista,
       t.id terapia_id, t.nombre terapia, t.precio tarifa,
       s.id sala_id, s.nombre sala,
       (SELECT sv.id FROM `servicios` sv WHERE sv.terapia_id=t.id AND sv.activo=1 ORDER BY sv.id LIMIT 1) servicio_id,
       (SELECT sv.nombre FROM `servicios` sv WHERE sv.terapia_id=t.id AND sv.activo=1 ORDER BY sv.id LIMIT 1) servicio,
       (SELECT h.id FROM `historial_citas` h WHERE h.cita_id=c.id LIMIT 1) historial_id,
       (SELECT COALESCE(SUM(pg.monto),0) FROM `pagos` pg WHERE pg.cita_id=c.id AND pg.estado='pagado') total_pagado,
       (SELECT COUNT(*) FROM `evaluaciones` ev WHERE ev.cita_id=c.id) evaluaciones
  FROM `citas` c
  JOIN `pacientes` p ON p.id=c.paciente_id
  JOIN `usuarios` up ON up.id=p.usuario_id
  JOIN `especialistas` e ON e.id=c.especialista_id
  JOIN `usuarios` ue ON ue.id=e.usuario_id
  JOIN `terapias` t ON t.id=e.terapia_id
  JOIN `salas` s ON s.id=c.sala_id;

CREATE OR REPLACE VIEW `v_int_pagos` AS
SELECT pg.id pago_id, pg.cita_id, pg.paciente_id, up.nombre paciente,
       pg.metodo, pg.estado, pg.monto, pg.referencia, pg.transaccion_id,
       pg.creado, pg.pagado_en,
       c.fecha, c.hora, c.estado estado_cita,
       ue.nombre especialista, t.nombre terapia,
       CASE WHEN pg.metodo='demo' THEN 1 ELSE 0 END es_demo
  FROM `pagos` pg
  JOIN `pacientes` p ON p.id=pg.paciente_id
  JOIN `usuarios` up ON up.id=p.usuario_id
  JOIN `citas` c ON c.id=pg.cita_id
  JOIN `especialistas` e ON e.id=c.especialista_id
  JOIN `usuarios` ue ON ue.id=e.usuario_id
  JOIN `terapias` t ON t.id=e.terapia_id;

CREATE OR REPLACE VIEW `v_int_historial` AS
SELECT h.id historial_id, h.cita_id, h.fecha_cita, h.hora_cita,
       h.estado estado_legacy, c.estado estado_web,
       p.id paciente_id, up.nombre paciente,
       t.id terapeuta_id, ue.nombre terapeuta,
       e.id especialista_id, sv.id servicio_id, sv.nombre servicio,
       h.descripcion,
       (SELECT COUNT(*) FROM `evaluaciones` ev WHERE ev.cita_id=c.id) evaluaciones,
       (SELECT COUNT(*) FROM `notas_clinicas` nc WHERE nc.cita_web_id=c.id) notas_clinicas
  FROM `historial_citas` h
  LEFT JOIN `citas` c ON c.id=h.cita_id
  LEFT JOIN `pacientes` p ON p.id=h.paciente_id
  LEFT JOIN `usuarios` up ON up.id=p.usuario_id
  LEFT JOIN `terapeutas` t ON t.id=h.terapeuta_id
  LEFT JOIN `especialistas` e ON e.id=COALESCE(h.especialista_id,t.especialista_id)
  LEFT JOIN `usuarios` ue ON ue.id=e.usuario_id
  LEFT JOIN `servicios` sv ON sv.id=h.servicio_id;

CREATE OR REPLACE VIEW `v_int_catalogo` AS
SELECT t.id terapia_id, t.nombre terapia, t.descripcion, t.precio, t.activo,
       es.id especialidad_id, es.nombre especialidad,
       sv.id servicio_id, sv.nombre servicio, sv.duracion_min
  FROM `terapias` t
  LEFT JOIN `especialidades` es ON es.terapia_id=t.id
  LEFT JOIN `servicios` sv ON sv.terapia_id=t.id;

CREATE OR REPLACE VIEW `v_int_agenda` AS
SELECT h.id horario_id, h.dia, h.inicio, h.fin,
       CASE h.dia WHEN 0 THEN 'Lunes' WHEN 1 THEN 'Martes' WHEN 2 THEN 'Miércoles'
                  WHEN 3 THEN 'Jueves' WHEN 4 THEN 'Viernes' WHEN 5 THEN 'Sábado' ELSE 'Domingo' END dia_nombre,
       e.id especialista_id, u.nombre especialista, t.nombre terapia,
       (SELECT COUNT(*) FROM `citas` c WHERE c.especialista_id=e.id
          AND DAYOFWEEK(c.fecha)=h.dia+2 AND c.estado<>'cancelada') citas_en_ese_dia
  FROM `horarios` h
  JOIN `especialistas` e ON e.id=h.especialista_id
  JOIN `usuarios` u ON u.id=e.usuario_id
  JOIN `terapias` t ON t.id=e.terapia_id;

-- Conteo de las 32 tablas: sirve para ver cuáles están vacías y por qué.
CREATE OR REPLACE VIEW `v_int_estado_tablas` AS
SELECT 'usuarios' tabla, COUNT(*) filas FROM `usuarios`
UNION ALL SELECT 'sesiones', COUNT(*) FROM `sesiones`
UNION ALL SELECT 'terapias', COUNT(*) FROM `terapias`
UNION ALL SELECT 'servicios', COUNT(*) FROM `servicios`
UNION ALL SELECT 'especialistas', COUNT(*) FROM `especialistas`
UNION ALL SELECT 'pacientes', COUNT(*) FROM `pacientes`
UNION ALL SELECT 'horarios', COUNT(*) FROM `horarios`
UNION ALL SELECT 'salas', COUNT(*) FROM `salas`
UNION ALL SELECT 'equipos', COUNT(*) FROM `equipos`
UNION ALL SELECT 'citas', COUNT(*) FROM `citas`
UNION ALL SELECT 'tratamientos', COUNT(*) FROM `tratamientos`
UNION ALL SELECT 'evaluaciones', COUNT(*) FROM `evaluaciones`
UNION ALL SELECT 'mensajes', COUNT(*) FROM `mensajes`
UNION ALL SELECT 'pagos', COUNT(*) FROM `pagos`
UNION ALL SELECT 'roles', COUNT(*) FROM `roles`
UNION ALL SELECT 'configuracion', COUNT(*) FROM `configuracion`
UNION ALL SELECT 'especialidades', COUNT(*) FROM `especialidades`
UNION ALL SELECT 'terapeutas', COUNT(*) FROM `terapeutas`
UNION ALL SELECT 'horarios_medico', COUNT(*) FROM `horarios_medico`
UNION ALL SELECT 'excepciones_horario', COUNT(*) FROM `excepciones_horario`
UNION ALL SELECT 'historial_citas', COUNT(*) FROM `historial_citas`
UNION ALL SELECT 'notas_clinicas', COUNT(*) FROM `notas_clinicas`
UNION ALL SELECT 'notificaciones', COUNT(*) FROM `notificaciones`
UNION ALL SELECT 'evaluaciones_iniciales', COUNT(*) FROM `evaluaciones_iniciales`
UNION ALL SELECT 'pagos_legacy', COUNT(*) FROM `pagos_legacy`
UNION ALL SELECT 'paquetes_sesiones', COUNT(*) FROM `paquetes_sesiones`
UNION ALL SELECT 'paquete_sesiones_uso', COUNT(*) FROM `paquete_sesiones_uso`
UNION ALL SELECT 'rehabilitaciones', COUNT(*) FROM `rehabilitaciones`
UNION ALL SELECT 'consentimientos', COUNT(*) FROM `consentimientos`
UNION ALL SELECT 'opiniones', COUNT(*) FROM `opiniones`
UNION ALL SELECT 'otp_verificaciones', COUNT(*) FROM `otp_verificaciones`
UNION ALL SELECT 'logs_auditoria', COUNT(*) FROM `logs_auditoria`;

-- Registros huérfanos o pendientes de cargar (ideal: todos en 0).
CREATE OR REPLACE VIEW `v_int_diagnostico` AS
SELECT 'pacientes sin usuario' problema, COUNT(*) n FROM `pacientes` p LEFT JOIN `usuarios` u ON u.id=p.usuario_id WHERE u.id IS NULL
UNION ALL SELECT 'pacientes sin DNI', COUNT(*) FROM `pacientes` WHERE dni IS NULL OR dni=''
UNION ALL SELECT 'especialistas sin terapia', COUNT(*) FROM `especialistas` WHERE terapia_id IS NULL
UNION ALL SELECT 'especialistas inactivos', COUNT(*) FROM `especialistas` e JOIN `usuarios` u ON u.id=e.usuario_id WHERE u.activo=0
UNION ALL SELECT 'citas sin sala', COUNT(*) FROM `citas` WHERE sala_id IS NULL
UNION ALL SELECT 'citas sin pago (informativo: citas antiguas/demo)', COUNT(*) FROM `citas` c WHERE c.estado IN ('confirmada','atendida')
   AND NOT EXISTS (SELECT 1 FROM `pagos` pg WHERE pg.cita_id=c.id AND pg.estado='pagado')
UNION ALL SELECT 'pagos sin cita', COUNT(*) FROM `pagos` pg LEFT JOIN `citas` c ON c.id=pg.cita_id WHERE c.id IS NULL
UNION ALL SELECT 'terapias sin especialidad', COUNT(*) FROM `terapias` t WHERE NOT EXISTS (SELECT 1 FROM `especialidades` e WHERE e.terapia_id=t.id)
UNION ALL SELECT 'terapias sin servicio', COUNT(*) FROM `terapias` t WHERE NOT EXISTS (SELECT 1 FROM `servicios` s WHERE s.terapia_id=t.id)
UNION ALL SELECT 'servicios sin terapia', COUNT(*) FROM `servicios` WHERE terapia_id IS NULL
UNION ALL SELECT 'especialidades sin terapia', COUNT(*) FROM `especialidades` WHERE terapia_id IS NULL
UNION ALL SELECT 'terapeutas sin especialista', COUNT(*) FROM `terapeutas` WHERE especialista_id IS NULL
UNION ALL SELECT 'horarios_medico sin especialista', COUNT(*) FROM `horarios_medico` WHERE especialista_id IS NULL
UNION ALL SELECT 'excepciones sin especialista', COUNT(*) FROM `excepciones_horario` WHERE especialista_id IS NULL
UNION ALL SELECT 'historial sin cita web', COUNT(*) FROM `historial_citas` WHERE cita_id IS NULL
UNION ALL SELECT 'notas clínicas sin cita web', COUNT(*) FROM `notas_clinicas` WHERE cita_web_id IS NULL
UNION ALL SELECT 'notificaciones sin cita web', COUNT(*) FROM `notificaciones` WHERE cita_id IS NOT NULL AND cita_web_id IS NULL
UNION ALL SELECT 'pagos legacy sin cita web', COUNT(*) FROM `pagos_legacy` WHERE cita_web_id IS NULL
UNION ALL SELECT 'paquetes sin terapia', COUNT(*) FROM `paquetes_sesiones` WHERE terapia_id IS NULL
UNION ALL SELECT 'rehabilitaciones sin cita web', COUNT(*) FROM `rehabilitaciones` WHERE cita_id IS NULL
UNION ALL SELECT 'OTP sin usuario', COUNT(*) FROM `otp_verificaciones` WHERE usuario_id IS NULL;

-- =====================================================================
-- 8. Verificación rápida
-- =====================================================================
-- SELECT * FROM v_int_estado_tablas ORDER BY filas DESC;
-- SELECT * FROM v_int_diagnostico WHERE n > 0;
-- SELECT * FROM v_int_catalogo;
-- SELECT * FROM v_int_citas ORDER BY fecha DESC, hora;
-- SELECT * FROM v_int_pagos ORDER BY creado DESC;
-- SELECT * FROM v_int_historial ORDER BY fecha_cita DESC;
-- SELECT * FROM v_int_agenda ORDER BY dia, inicio;

-- Las utilidades ya no se necesitan; se recrean en cada importación.
DROP PROCEDURE IF EXISTS `sp_int_col`;
DROP PROCEDURE IF EXISTS `sp_int_idx`;
DROP PROCEDURE IF EXISTS `sp_int_fk`;

-- Fin del script.
