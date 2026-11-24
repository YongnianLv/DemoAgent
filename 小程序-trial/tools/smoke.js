#!/usr/bin/env node
/**
 * 数据层冒烟测试（Node 环境）
 *
 *   node tools/smoke.js
 *
 * 小程序里没有 wx.request 之外的东西，所以这里用 Node 的 https 模拟一个 wx，
 * 把 services/ 下的数据层原样跑一遍，验证「解析逻辑对真实接口是否成立」。
 *
 * 这一步不做任何 UI 渲染，只回答一个问题：每个接口能不能拿到结构正确的数据。
 * 校验脚本 tools/validate.js 管语法，这个脚本管数据。
 */
const https = require('https');

/* ---------------- 伪造小程序运行时 ---------------- */

const storage = {};

global.wx = {
  request(opt) {
    const url = opt.url;
    const headers = Object.assign({ 'User-Agent': 'Mozilla/5.0' }, opt.header || {});

    https.get(url, { headers, timeout: opt.timeout || 15000 }, (res) => {
      const chunks = [];
      res.on('data', (c) => chunks.push(c));
      res.on('end', () => {
        // 腾讯行情是 GBK：数值都是 ASCII，按 latin1 逐字节保留即可，
        // 中文会乱码（代码里也不用接口给的中文名）
        const isText = opt.dataType === 'text';
        const body = Buffer.concat(chunks).toString(isText ? 'latin1' : 'utf8');
        res.statusCode;
        let data = body;
        if (!isText) {
          try {
            data = JSON.parse(body);
          } catch (e) {
            data = body;
          }
        }
        opt.success && opt.success({ statusCode: res.statusCode, data, header: res.headers });
      });
    }).on('error', (e) => {
      opt.fail && opt.fail({ errMsg: 'request:fail ' + e.message });
    }).on('timeout', function () {
      this.destroy(new Error('timeout'));
    });
  },
  getStorageSync(k) {
    return storage[k];
  },
  setStorageSync(k, v) {
    storage[k] = v;
  },
  removeStorageSync(k) {
    delete storage[k];
  }
};

/* ---------------- 测试骨架 ---------------- */

const results = [];

async function check(name, fn) {
  const t0 = Date.now();
  try {
    const info = await fn();
    results.push({ name, ok: true, ms: Date.now() - t0, info });
  } catch (e) {
    results.push({ name, ok: false, ms: Date.now() - t0, info: e.message });
  }
}

function must(cond, msg) {
  if (!cond) throw new Error(msg);
}

/* ---------------- 用例 ---------------- */

(async function main() {
  const em = require('../miniprogram/services/eastmoney');
  const tx = require('../miniprogram/services/tencent');
  const agent = require('../miniprogram/services/agent');

  await check('腾讯 · 全球指数', async () => {
    const r = await tx.overview();
    must(r.data.length >= 3, '指数条数不足：' + r.data.length);
    must(r.data[0].price > 0, '指数价格为 0');
    return r.data.length + ' 条，首条 ' + r.data[0].name + ' ' + r.data[0].price + '（' + r.data[0].change_percent + '%）';
  });

  await check('腾讯 · 美股 ETF', async () => {
    const r = await tx.usEtfList({});
    must(r.data.length >= 5, '美股 ETF 条数不足：' + r.data.length);
    must(r.data[0].name && r.data[0].name !== r.data[0].code, '名称没用本地清单');
    return r.data.length + ' 条，首条 ' + r.data[0].name + ' ' + r.data[0].price;
  });

  await check('东财 · 主力资金榜', async () => {
    const r = await em.hotMoney(6);
    must(r.stocks.length > 0, '个股榜为空');
    // 盘前资金字段返回 null（页面显示 "--"），收盘后是数字
    const v = r.stocks[0].main_net_flow;
    must(v === null || typeof v === 'number', 'main_net_flow 类型异常：' + typeof v);
    const flow = v === null ? '盘前无资金' : (v / 1e8).toFixed(2) + '亿';
    return '个股 ' + r.stocks.length + ' 个 / ETF ' + r.etfs.length + ' 个，首位 ' +
      r.stocks[0].name + ' ' + flow;
  });

  await check('东财 · ETF 列表', async () => {
    const r = await em.etfList({ limit: 20 });
    must(r.data.length > 0, '列表为空');
    must(r.total > 0, 'total 为 0');
    const row = r.data[0];
    must(row.code && row.name, '缺少代码或名称');
    return '共 ' + r.total + ' 只，本页 ' + r.data.length + ' 条，首位 ' +
      row.name + ' ' + row.price + '（' + row.change_percent + '%）';
  });

  await check('东财 · 搜索', async () => {
    const r = await em.search('510300', 3);
    must(r.data.length > 0, '搜索无结果');
    return r.data.map((x) => x.code + ' ' + x.name).join(' / ');
  });

  await check('东财 · 资金流（H5）', async () => {
    const r = await em.fundFlow('510300');
    must(r.history.length > 5, '历史条数不足');
    must(r.today.close > 0, '收盘价为 0');
    must(typeof r.accum['5d'] === 'number', '累计不是数字');
    return r.name + ' 最新 ' + r.today.date + ' 收 ' + r.today.close +
      '，主力 ' + r.today.main_net_yi.toFixed(2) + '亿，5日累计 ' + r.accum['5d'] + '亿';
  });

  await check('东财 · 7x24 快讯', async () => {
    const r = await em.news(5);
    must(r.data.length > 0, '快讯为空');
    return r.data.length + ' 条，首条 ' + r.data[0].title.slice(0, 24);
  });

  await check('聚合 · 今日机会', async () => {
    const r = await em.opportunities();
    return '资金共振 ' + r.groups.flow_in.length + ' 个 / 强势 ' + r.groups.surge.length +
      ' 个，首条 ' + (r.items[0] ? r.items[0].name : '—');
  });

  await check('规则 · 今日研判', async () => {
    const r = await agent.dailyBrief();
    must(r.headline, '没有结论');
    must(r.points.length > 0, '没有要点');
    return r.headline;
  });

  await check('规则 · AI 问答（大盘）', async () => {
    const r = await agent.chat('今天大盘怎么样');
    must(r.answer && r.answer.length > 10, '回答过短');
    return r.answer.slice(0, 60);
  });

  await check('规则 · AI 问答（标的）', async () => {
    const r = await agent.chat('帮我看下 510300 的资金');
    must(r.answer.indexOf('510300') >= 0, '回答里没提到代码');
    return r.answer.slice(0, 60);
  });

  await check('规则 · 行情总结', async () => {
    const r = await agent.marketReview('professional');
    must(r.article.length > 40, '正文过短');
    return r.article.slice(0, 50).replace(/\n/g, ' ');
  });

  /* ---------------- 报告 ---------------- */

  console.log('\n数据层冒烟测试\n' + '='.repeat(64));
  for (const r of results) {
    console.log((r.ok ? '✓' : '✗') + ' ' + r.name.padEnd(24, ' ') +
      String(r.ms + 'ms').padStart(7, ' ') + '  ' + r.info);
  }
  const fail = results.filter((r) => !r.ok).length;
  console.log('='.repeat(64));
  console.log(fail ? `✗ ${fail}/${results.length} 项失败` : `✓ 全部通过（${results.length} 项）`);
  process.exit(fail ? 1 : 0);
})();
