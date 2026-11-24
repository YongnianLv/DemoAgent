-- ============================================================
-- 游龙 Agent · MySQL 初始化脚本
-- 由 docker-entrypoint-initdb.d 在「数据卷首次初始化」时自动执行。
-- 注意：仅在 zhitou-mysql 卷为空时执行一次；重建卷才会重跑。
-- ============================================================

SET NAMES utf8mb4;

-- ------------------------------------------------------------
-- 资金流每日明细缓存（东方财富 push2his）
-- 说明：代码中无自动建表逻辑（见 data_sources/fflow_db.py），必须预先创建。
-- 精度：主力/大单为「亿」保留 6 位小数；超大/中/小单为「万」保留 4 位，
--      保证前端统一按万元展示时不丢精度。
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS fund_flow_daily (
  code          VARCHAR(12)   NOT NULL                COMMENT '标的代码（去市场后缀）',
  trade_date    DATE          NOT NULL                COMMENT '交易日',
  name          VARCHAR(50)   DEFAULT NULL            COMMENT '标的名称',
  is_etf        TINYINT(1)    NOT NULL DEFAULT 0      COMMENT '1=ETF 0=股票',
  close         DECIMAL(20,6) DEFAULT NULL            COMMENT '收盘价',
  change_pct    DECIMAL(20,6) DEFAULT NULL            COMMENT '涨跌幅%',
  main_net_yi   DECIMAL(20,6) DEFAULT NULL            COMMENT '主力净流入(亿)',
  main_ratio    DECIMAL(20,6) DEFAULT NULL            COMMENT '主力净占比%',
  super_net_wan DECIMAL(20,4) DEFAULT NULL            COMMENT '超大单净额(万)',
  super_ratio   DECIMAL(20,6) DEFAULT NULL            COMMENT '超大单净占比%',
  big_net_yi    DECIMAL(20,6) DEFAULT NULL            COMMENT '大单净额(亿)',
  big_ratio     DECIMAL(20,6) DEFAULT NULL            COMMENT '大单净占比%',
  mid_net_wan   DECIMAL(20,4) DEFAULT NULL            COMMENT '中单净额(万)',
  mid_ratio     DECIMAL(20,6) DEFAULT NULL            COMMENT '中单净占比%',
  small_net_wan DECIMAL(20,4) DEFAULT NULL            COMMENT '小单净额(万)',
  small_ratio   DECIMAL(20,6) DEFAULT NULL            COMMENT '小单净占比%',
  source        VARCHAR(30)   DEFAULT NULL            COMMENT '数据来源',
  updated_at    DATETIME      DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (code, trade_date),
  KEY idx_trade_date (trade_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='资金流每日明细缓存';

-- ------------------------------------------------------------
-- 以下 4 张表 services/db.py 也会自动建（IF NOT EXISTS），此处预建以避免
-- 首次启动时的并发建表竞争。
-- ------------------------------------------------------------

-- 应用设置（LLM / 监控策略 / 用户，键值 JSON 分节）
CREATE TABLE IF NOT EXISTS app_settings (
  section    VARCHAR(40) NOT NULL PRIMARY KEY COMMENT '配置分组: llm/monitor/users',
  payload    JSON NULL COMMENT '配置 JSON',
  updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 信号日志（追加式，按 code+type+time 去重）
CREATE TABLE IF NOT EXISTS signals_journal (
  id          BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
  code        VARCHAR(12) NOT NULL,
  name        VARCHAR(50) DEFAULT NULL,
  signal_type VARCHAR(30) NOT NULL,
  signal_time VARCHAR(30) DEFAULT NULL,
  created_at  VARCHAR(30) DEFAULT NULL,
  payload     JSON NULL,
  UNIQUE KEY uk_code_type_time (code, signal_type, signal_time),
  KEY idx_signal_type (signal_type),
  KEY idx_created (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 监控池（每标的一行）
CREATE TABLE IF NOT EXISTS monitor_pool (
  code       VARCHAR(12) NOT NULL PRIMARY KEY,
  name       VARCHAR(50) DEFAULT NULL,
  score      INT DEFAULT 0,
  sources    JSON NULL,
  asset      VARCHAR(10) DEFAULT 'stock',
  updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 策略回测结果
CREATE TABLE IF NOT EXISTS strategy_stats (
  code       VARCHAR(12) NOT NULL PRIMARY KEY,
  name       VARCHAR(50) DEFAULT NULL,
  payload    JSON NULL COMMENT '回测+点位完整结果',
  updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
