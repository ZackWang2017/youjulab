const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const context = { document: { querySelectorAll: () => [] } };
vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../static/admin.js'), 'utf8'), context);

test('proxy HTML and authentication errors produce actionable messages', () => {
  const message = context.uploadErrorMessage;
  assert.match(message(413, '<html>too large</html>'), /Nginx/);
  assert.match(message(401, ''), /重新登录/);
  assert.match(message(403, ''), /刷新页面/);
  assert.match(message(504, ''), /超时/);
  assert.match(message(500, JSON.stringify({ error: '磁盘空间不足' })), /磁盘空间不足/);
  assert.match(message(400, JSON.stringify({ detail: '格式不正确' })), /格式不正确/);
  assert.match(message(500, '<html>error</html>'), /HTTP 500/);
});
