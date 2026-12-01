-- =====================================================================
-- MOOVA Clinic - esquema + datos de demostración para MySQL
-- =====================================================================
-- Generado a partir de main.py (SCHEMA + seed()), con fecha de referencia
-- 2026-11-23. Las fechas de las citas son relativas a ese día.
-- Base destino: moovaclinic_db (ya existente en alwaysdata; este script la reemplaza).
-- El catálogo de terapias/servicios se copió de la BD anterior del proyecto.
--
-- Requisitos: MariaDB 10.2+ / MySQL 8.0.13+ (columnas generadas, CHECK y
-- DEFAULT (CURRENT_DATE)). Probado en MariaDB 11.4.13.
-- Importar:
--   mysql -u root -p moovaclinic_db < moova_mysql.sql
-- o desde phpMyAdmin: Importar -> seleccionar este archivo.
--
-- AVISO: el bloque DROP borra las tablas si ya existen. Coméntalo si vas a
-- importar sobre una base con datos que quieras conservar.
--
-- SEGURIDAD: las cuentas de demostración se insertan con un hash inválido
-- ('!'), por lo que no tienen contraseña utilizable. Define contraseñas
-- propias al crear la base o restablécelas desde la app/panel. No hay
-- credenciales fijas en este archivo.
-- =====================================================================

SET NAMES utf8mb4;
SET FOREIGN_KEY_CHECKS = 0;

DROP TABLE IF EXISTS `evaluaciones`;
DROP TABLE IF EXISTS `tratamientos`;
DROP TABLE IF EXISTS `citas`;
DROP TABLE IF EXISTS `pagos`;
DROP TABLE IF EXISTS `logs_auditoria`;
DROP TABLE IF EXISTS `notificaciones`;
DROP TABLE IF EXISTS `equipos`;
DROP TABLE IF EXISTS `salas`;
DROP TABLE IF EXISTS `horarios`;
DROP TABLE IF EXISTS `pacientes`;
DROP TABLE IF EXISTS `especialistas`;
DROP TABLE IF EXISTS `terapias`;
DROP TABLE IF EXISTS `servicios`;
DROP TABLE IF EXISTS `sesiones`;
DROP TABLE IF EXISTS `mensajes`;
DROP TABLE IF EXISTS `usuarios`;

-- ---------------------------------------------------------------------
-- Estructura
-- ---------------------------------------------------------------------

CREATE TABLE `usuarios` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `nombre` VARCHAR(80) NOT NULL,
  `email` VARCHAR(255) NOT NULL,
  `pw` VARCHAR(255) NOT NULL COMMENT 'PBKDF2-SHA256: salt$hash, 100000 iteraciones',
  `rol` ENUM('admin','especialista','paciente') NOT NULL,
  `telefono` VARCHAR(20) DEFAULT NULL,
  `activo` TINYINT(1) NOT NULL DEFAULT 1,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_usuarios_email` (`email`),
  KEY `idx_usuarios_rol` (`rol`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `sesiones` (
  `token` VARCHAR(64) NOT NULL,
  `usuario_id` INT NOT NULL,
  `creado` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`token`),
  KEY `idx_sesiones_usuario` (`usuario_id`),
  KEY `idx_sesiones_creado` (`creado`),
  CONSTRAINT `fk_sesiones_usuario` FOREIGN KEY (`usuario_id`) REFERENCES `usuarios` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `terapias` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `nombre` VARCHAR(120) NOT NULL,
  `descripcion` TEXT,
  `precio` DECIMAL(10,2) NOT NULL DEFAULT 60.00,
  `activo` TINYINT(1) NOT NULL DEFAULT 1,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `servicios` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `nombre` VARCHAR(120) NOT NULL,
  `duracion_min` INT DEFAULT NULL,
  `activo` TINYINT(1) NOT NULL DEFAULT 1,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `especialistas` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `usuario_id` INT NOT NULL,
  `terapia_id` INT NOT NULL,
  `cmp` VARCHAR(30) DEFAULT NULL,
  `bio` VARCHAR(400) DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_especialistas_usuario` (`usuario_id`),
  KEY `idx_especialistas_terapia` (`terapia_id`),
  CONSTRAINT `fk_especialistas_usuario` FOREIGN KEY (`usuario_id`) REFERENCES `usuarios` (`id`),
  CONSTRAINT `fk_especialistas_terapia` FOREIGN KEY (`terapia_id`) REFERENCES `terapias` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `pacientes` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `usuario_id` INT NOT NULL,
  `dni` VARCHAR(20) DEFAULT NULL,
  `nacimiento` DATE DEFAULT NULL,
  `direccion` VARCHAR(150) DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_pacientes_usuario` (`usuario_id`),
  CONSTRAINT `fk_pacientes_usuario` FOREIGN KEY (`usuario_id`) REFERENCES `usuarios` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `horarios` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `especialista_id` INT NOT NULL,
  `dia` TINYINT NOT NULL COMMENT '0=Lunes ... 6=Domingo',
  `inicio` TIME NOT NULL,
  `fin` TIME NOT NULL,
  PRIMARY KEY (`id`),
  KEY `idx_horarios_esp_dia` (`especialista_id`,`dia`),
  CONSTRAINT `chk_horarios_dia` CHECK (`dia` BETWEEN 0 AND 6),
  CONSTRAINT `chk_horarios_orden` CHECK (`inicio` < `fin`),
  CONSTRAINT `fk_horarios_especialista` FOREIGN KEY (`especialista_id`) REFERENCES `especialistas` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `salas` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `nombre` VARCHAR(80) NOT NULL,
  `tipo` VARCHAR(80) DEFAULT NULL,
  `activo` TINYINT(1) NOT NULL DEFAULT 1,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `equipos` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `nombre` VARCHAR(120) NOT NULL,
  `sala_id` INT DEFAULT NULL,
  `estado` ENUM('operativo','mantenimiento','fuera de servicio') NOT NULL DEFAULT 'operativo',
  `prox_mantenimiento` DATE DEFAULT NULL,
  PRIMARY KEY (`id`),
  KEY `idx_equipos_sala` (`sala_id`),
  CONSTRAINT `fk_equipos_sala` FOREIGN KEY (`sala_id`) REFERENCES `salas` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- MariaDB/MySQL no admiten los índices parciales de SQLite. Como MariaDB
-- tampoco acepta funciones en columnas generadas, se usa triggers.
CREATE TABLE `citas` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `paciente_id` INT NOT NULL,
  `especialista_id` INT NOT NULL,
  `sala_id` INT NOT NULL,
  `fecha` DATE NOT NULL,
  `hora` CHAR(5) NOT NULL COMMENT 'HH:MM',
  `motivo` VARCHAR(300) DEFAULT NULL,
  `estado` ENUM('pendiente','confirmada','atendida','cancelada','ausente') NOT NULL DEFAULT 'pendiente',
  `recordatorio_enviado` TINYINT(1) NOT NULL DEFAULT 0,
  `recordatorio_enviado_en` DATETIME DEFAULT NULL,
  `recordatorio_error` VARCHAR(255) DEFAULT NULL,
  PRIMARY KEY (`id`),
  KEY `idx_citas_fecha` (`fecha`),
  KEY `idx_citas_estado` (`estado`),
  KEY `idx_citas_recordatorio` (`fecha`,`estado`,`recordatorio_enviado`),
  KEY `idx_citas_paciente` (`paciente_id`),
  KEY `idx_citas_especialista` (`especialista_id`),
  CONSTRAINT `fk_citas_paciente` FOREIGN KEY (`paciente_id`) REFERENCES `pacientes` (`id`),
  CONSTRAINT `fk_citas_especialista` FOREIGN KEY (`especialista_id`) REFERENCES `especialistas` (`id`),
  CONSTRAINT `fk_citas_sala` FOREIGN KEY (`sala_id`) REFERENCES `salas` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

DELIMITER $$
DROP TRIGGER IF EXISTS `mc_bi_cita_esp`$$
CREATE TRIGGER `mc_bi_cita_esp` BEFORE INSERT ON `citas` FOR EACH ROW
BEGIN
  IF NEW.estado <> 'cancelada' AND EXISTS (
    SELECT 1 FROM `citas` t WHERE t.especialista_id = NEW.especialista_id AND t.fecha = NEW.fecha
      AND t.hora = NEW.hora AND t.estado <> 'cancelada'
  ) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Horario ya reservado';
  END IF;
END$$

DROP TRIGGER IF EXISTS `mc_bu_cita_esp`$$
CREATE TRIGGER `mc_bu_cita_esp` BEFORE UPDATE ON `citas` FOR EACH ROW
BEGIN
  IF NEW.estado <> 'cancelada' AND EXISTS (
    SELECT 1 FROM `citas` t WHERE t.especialista_id = NEW.especialista_id AND t.fecha = NEW.fecha
      AND t.hora = NEW.hora AND t.estado <> 'cancelada' AND t.id <> NEW.id
  ) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Horario ya reservado';
  END IF;
END$$

DROP TRIGGER IF EXISTS `mc_bi_cita_sala`$$
CREATE TRIGGER `mc_bi_cita_sala` BEFORE INSERT ON `citas` FOR EACH ROW
BEGIN
  IF NEW.estado <> 'cancelada' AND EXISTS (
    SELECT 1 FROM `citas` t WHERE t.sala_id = NEW.sala_id AND t.fecha = NEW.fecha
      AND t.hora = NEW.hora AND t.estado <> 'cancelada'
  ) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Horario ya reservado';
  END IF;
END$$

DROP TRIGGER IF EXISTS `mc_bu_cita_sala`$$
CREATE TRIGGER `mc_bu_cita_sala` BEFORE UPDATE ON `citas` FOR EACH ROW
BEGIN
  IF NEW.estado <> 'cancelada' AND EXISTS (
    SELECT 1 FROM `citas` t WHERE t.sala_id = NEW.sala_id AND t.fecha = NEW.fecha
      AND t.hora = NEW.hora AND t.estado <> 'cancelada' AND t.id <> NEW.id
  ) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Horario ya reservado';
  END IF;
END$$

DROP TRIGGER IF EXISTS `mc_bi_cita_pac`$$
CREATE TRIGGER `mc_bi_cita_pac` BEFORE INSERT ON `citas` FOR EACH ROW
BEGIN
  IF NEW.estado <> 'cancelada' AND EXISTS (
    SELECT 1 FROM `citas` t WHERE t.paciente_id = NEW.paciente_id AND t.fecha = NEW.fecha
      AND t.hora = NEW.hora AND t.estado <> 'cancelada'
  ) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Horario ya reservado';
  END IF;
END$$

DROP TRIGGER IF EXISTS `mc_bu_cita_pac`$$
CREATE TRIGGER `mc_bu_cita_pac` BEFORE UPDATE ON `citas` FOR EACH ROW
BEGIN
  IF NEW.estado <> 'cancelada' AND EXISTS (
    SELECT 1 FROM `citas` t WHERE t.paciente_id = NEW.paciente_id AND t.fecha = NEW.fecha
      AND t.hora = NEW.hora AND t.estado <> 'cancelada' AND t.id <> NEW.id
  ) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Horario ya reservado';
  END IF;
END$$

DELIMITER ;

CREATE TABLE `tratamientos` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `paciente_id` INT NOT NULL,
  `especialista_id` INT NOT NULL,
  `diagnostico` VARCHAR(200) NOT NULL,
  `sesiones_total` INT NOT NULL,
  `estado` ENUM('activo','pausado','finalizado') NOT NULL DEFAULT 'activo',
  `indicaciones` TEXT,
  `inicio` DATE NOT NULL DEFAULT (CURRENT_DATE),
  PRIMARY KEY (`id`),
  KEY `idx_tratamientos_paciente` (`paciente_id`),
  KEY `idx_tratamientos_especialista` (`especialista_id`),
  CONSTRAINT `chk_tratamientos_sesiones` CHECK (`sesiones_total` BETWEEN 1 AND 100),
  CONSTRAINT `fk_tratamientos_paciente` FOREIGN KEY (`paciente_id`) REFERENCES `pacientes` (`id`),
  CONSTRAINT `fk_tratamientos_especialista` FOREIGN KEY (`especialista_id`) REFERENCES `especialistas` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `evaluaciones` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `cita_id` INT DEFAULT NULL,
  `paciente_id` INT NOT NULL,
  `especialista_id` INT NOT NULL,
  `fecha` DATE NOT NULL,
  `evaluacion` TEXT,
  `observaciones` TEXT,
  `indicaciones` TEXT,
  `progreso` INT NOT NULL DEFAULT 0,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_evaluaciones_cita` (`cita_id`) COMMENT 'mejora: evita evaluaciones duplicadas por cita',
  KEY `idx_evaluaciones_paciente` (`paciente_id`),
  KEY `idx_evaluaciones_especialista` (`especialista_id`),
  CONSTRAINT `chk_evaluaciones_progreso` CHECK (`progreso` BETWEEN 0 AND 100),
  CONSTRAINT `fk_evaluaciones_cita` FOREIGN KEY (`cita_id`) REFERENCES `citas` (`id`) ON DELETE SET NULL,
  CONSTRAINT `fk_evaluaciones_paciente` FOREIGN KEY (`paciente_id`) REFERENCES `pacientes` (`id`),
  CONSTRAINT `fk_evaluaciones_especialista` FOREIGN KEY (`especialista_id`) REFERENCES `especialistas` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `mensajes` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `nombre` VARCHAR(80) DEFAULT NULL,
  `email` VARCHAR(255) DEFAULT NULL,
  `mensaje` TEXT,
  `creado` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `pagos` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `cita_id` INT NOT NULL,
  `paciente_id` INT NOT NULL,
  `metodo` VARCHAR(20) NOT NULL,
  `monto` DECIMAL(10,2) NOT NULL,
  `referencia` VARCHAR(80) NOT NULL,
  `cobro_id` VARCHAR(120) DEFAULT NULL,
  `estado` ENUM('pendiente','pagado','vencido') NOT NULL DEFAULT 'pendiente',
  `transaccion_id` VARCHAR(120) DEFAULT NULL,
  `creado` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `pagado_en` DATETIME DEFAULT NULL,
  `vencido_en` DATETIME DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_pagos_referencia` (`referencia`),
  KEY `idx_pagos_cita` (`cita_id`),
  KEY `idx_pagos_estado_creado` (`estado`,`creado`),
  CONSTRAINT `fk_pagos_cita` FOREIGN KEY (`cita_id`) REFERENCES `citas` (`id`),
  CONSTRAINT `fk_pagos_paciente` FOREIGN KEY (`paciente_id`) REFERENCES `pacientes` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `logs_auditoria` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `usuario_id` INT DEFAULT NULL,
  `accion` VARCHAR(100) NOT NULL,
  `tabla_afectada` VARCHAR(50) DEFAULT NULL,
  `registro_id` INT DEFAULT NULL,
  `detalle` TEXT,
  `ip_origen` VARCHAR(45) DEFAULT NULL,
  `creado_en` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_logs_auditoria_creado` (`creado_en`),
  KEY `idx_logs_auditoria_accion` (`accion`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `notificaciones` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `paciente_id` INT NOT NULL,
  `cita_id` INT DEFAULT NULL,
  `canal` ENUM('sms','whatsapp','email') NOT NULL,
  `tipo` VARCHAR(50) NOT NULL,
  `enviado_en` DATETIME DEFAULT NULL,
  `estado` ENUM('enviado','fallido','pendiente') NOT NULL,
  `cita_web_id` INT DEFAULT NULL,
  PRIMARY KEY (`id`),
  KEY `idx_notificaciones_cita` (`cita_id`),
  KEY `idx_notificaciones_estado` (`estado`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

SET FOREIGN_KEY_CHECKS = 1;

-- ---------------------------------------------------------------------
-- Datos de demostración (mismo orden e IDs que main.py: seed())
-- ---------------------------------------------------------------------

INSERT INTO `terapias` (`id`,`nombre`,`descripcion`,`activo`) VALUES
  (1,'Fisioterapia','Sesiones de fisioterapia, 30 min por sesión',1),
  (2,'Rehabilitación','Rehabilitación integral y funcional',1),
  (3,'Masoterapia','Sesiones de masoterapia, 45 min por sesión',1);

INSERT INTO `servicios` (`id`,`nombre`,`duracion_min`,`activo`) VALUES
  (1,'Fisioterapia',30,1),
  (2,'Masoterapia',45,1);

INSERT INTO `usuarios` (`id`,`nombre`,`email`,`pw`,`rol`,`telefono`,`activo`) VALUES
  (1,'Administración MOOVA','admin@moova.pe','!','admin',NULL,1),
  (2,'Lic. Becky Ventosilla','dra.quispe@moova.pe','!','especialista',NULL,1),
  (3,'Lic. Bryan Navarro','marco.huaman@moova.pe','!','especialista',NULL,1),
  (4,'Lic. Myriam Trigoso','andrea.rojas@moova.pe','!','especialista',NULL,1),
  (5,'Lic. Diego Salas','diego.salas@moova.pe','!','especialista',NULL,1),
  (6,'Carlos Mendoza','paciente@moova.pe','!','paciente','964000111',1),
  (7,'Rosa Paucar','rosa.paucar@moova.pe','!','paciente','964000111',1);

INSERT INTO `especialistas` (`id`,`usuario_id`,`terapia_id`,`cmp`,`bio`) VALUES
  (1,2,1,'CTMP 10234','Especialista en lesiones de rodilla y columna. 9 años de experiencia.'),
  (2,3,2,'CTMP 11877','Neurorehabilitación del adulto, marcha y equilibrio.'),
  (3,4,3,'CTMP 12456','Readaptación deportiva y prevención de recaídas.'),
  (4,5,2,'CTMP 13092','Estimulación motriz y terapia lúdica infantil.');

INSERT INTO `horarios` (`id`,`especialista_id`,`dia`,`inicio`,`fin`) VALUES
  (1,1,0,'08:00:00','13:00:00'),
  (2,1,0,'15:00:00','19:00:00'),
  (3,1,1,'08:00:00','13:00:00'),
  (4,1,1,'15:00:00','19:00:00'),
  (5,1,2,'08:00:00','13:00:00'),
  (6,1,2,'15:00:00','19:00:00'),
  (7,1,3,'08:00:00','13:00:00'),
  (8,1,3,'15:00:00','19:00:00'),
  (9,1,4,'08:00:00','13:00:00'),
  (10,1,4,'15:00:00','19:00:00'),
  (11,2,0,'08:00:00','13:00:00'),
  (12,2,0,'15:00:00','19:00:00'),
  (13,2,1,'08:00:00','13:00:00'),
  (14,2,1,'15:00:00','19:00:00'),
  (15,2,2,'08:00:00','13:00:00'),
  (16,2,2,'15:00:00','19:00:00'),
  (17,2,3,'08:00:00','13:00:00'),
  (18,2,3,'15:00:00','19:00:00'),
  (19,2,4,'08:00:00','13:00:00'),
  (20,2,4,'15:00:00','19:00:00'),
  (21,3,0,'08:00:00','13:00:00'),
  (22,3,0,'15:00:00','19:00:00'),
  (23,3,1,'08:00:00','13:00:00'),
  (24,3,1,'15:00:00','19:00:00'),
  (25,3,2,'08:00:00','13:00:00'),
  (26,3,2,'15:00:00','19:00:00'),
  (27,3,3,'08:00:00','13:00:00'),
  (28,3,3,'15:00:00','19:00:00'),
  (29,3,4,'08:00:00','13:00:00'),
  (30,3,4,'15:00:00','19:00:00'),
  (31,4,0,'08:00:00','13:00:00'),
  (32,4,0,'15:00:00','19:00:00'),
  (33,4,1,'08:00:00','13:00:00'),
  (34,4,1,'15:00:00','19:00:00'),
  (35,4,2,'08:00:00','13:00:00'),
  (36,4,2,'15:00:00','19:00:00'),
  (37,4,3,'08:00:00','13:00:00'),
  (38,4,3,'15:00:00','19:00:00'),
  (39,4,4,'08:00:00','13:00:00'),
  (40,4,4,'15:00:00','19:00:00');

INSERT INTO `salas` (`id`,`nombre`,`tipo`,`activo`) VALUES
  (1,'Sala Movimiento 1','Fisioterapia',1),
  (2,'Sala Movimiento 2','Fisioterapia',1),
  (3,'Gimnasio terapéutico','Ejercicio',1),
  (4,'Sala Neuro','Neurorehabilitación',1);

INSERT INTO `equipos` (`id`,`nombre`,`sala_id`,`estado`,`prox_mantenimiento`) VALUES
  (1,'Ultrasonido terapéutico',1,'operativo','2027-01-22'),
  (2,'Electroestimulador TENS',1,'operativo','2026-11-28'),
  (3,'Barras paralelas',3,'operativo','2027-02-21'),
  (4,'Cinta de marcha',3,'mantenimiento','2026-11-26'),
  (5,'Láser terapéutico',2,'operativo','2027-01-07'),
  (6,'Exoesqueleto de marcha',4,'operativo','2026-12-23');

INSERT INTO `pacientes` (`id`,`usuario_id`,`dni`,`nacimiento`,`direccion`) VALUES
  (1,6,'72345678',NULL,NULL),
  (2,7,'41234567',NULL,NULL);

INSERT INTO `citas` (`id`,`paciente_id`,`especialista_id`,`sala_id`,`fecha`,`hora`,`motivo`,`estado`) VALUES
  (1,1,1,1,'2026-11-09','09:00','Dolor de tobillo tras torcedura','atendida'),
  (2,1,1,1,'2026-11-16','09:00','Control de evolución','atendida'),
  (3,1,1,1,'2026-11-24','10:00','Sesión de fortalecimiento','pendiente'),
  (4,2,1,2,'2026-11-23','15:00','Dolor lumbar','confirmada'),
  (5,2,2,4,'2026-11-25','11:00','Evaluación de marcha','confirmada');

INSERT INTO `tratamientos` (`id`,`paciente_id`,`especialista_id`,`diagnostico`,`sesiones_total`,`estado`,`indicaciones`,`inicio`) VALUES
  (1,1,1,'Esguince de tobillo grado II',10,'activo','Hielo 15 min dos veces al día. Evitar saltos. Hacer los ejercicios de movilidad indicados.','2026-11-09');

INSERT INTO `evaluaciones` (`id`,`cita_id`,`paciente_id`,`especialista_id`,`fecha`,`evaluacion`,`observaciones`,`indicaciones`,`progreso`) VALUES
  (1,1,1,1,'2026-11-09','Edema moderado y dolor al apoyar. Flexión dorsal limitada.','Buena respuesta al frío local.','Reposo relativo y hielo.',20),
  (2,2,1,1,'2026-11-16','Edema reducido. Apoya sin dolor.','Inicia fortalecimiento suave.','Ejercicios con banda elástica, 3 series de 12.',45);

-- ---------------------------------------------------------------------
-- Verificación rápida
-- ---------------------------------------------------------------------
-- SELECT 'usuarios' tabla, COUNT(*) n FROM usuarios
-- UNION ALL SELECT 'terapias', COUNT(*) FROM terapias
-- UNION ALL SELECT 'servicios', COUNT(*) FROM servicios
-- UNION ALL SELECT 'especialistas', COUNT(*) FROM especialistas
-- UNION ALL SELECT 'horarios', COUNT(*) FROM horarios
-- UNION ALL SELECT 'salas', COUNT(*) FROM salas
-- UNION ALL SELECT 'equipos', COUNT(*) FROM equipos
-- UNION ALL SELECT 'pacientes', COUNT(*) FROM pacientes
-- UNION ALL SELECT 'citas', COUNT(*) FROM citas
-- UNION ALL SELECT 'tratamientos', COUNT(*) FROM tratamientos
-- UNION ALL SELECT 'evaluaciones', COUNT(*) FROM evaluaciones;
-- Esperado: 7, 3, 2, 4, 40, 4, 6, 2, 5, 1, 2.
