document.querySelectorAll('time[datetime]').forEach(time => {
  time.textContent = new Date(time.dateTime).toLocaleString('zh-CN', { hour12: false });
});
document.querySelectorAll('form').forEach(form => {
  form.addEventListener('submit', event => {
    if (form.classList.contains('upload')) return;
    if (form.dataset.confirm && !confirm(form.dataset.confirm)) {
      event.preventDefault();
      return;
    }
    if (form.querySelector('[name="platform"]')?.value === 'win32' && form.querySelector('[name="arch"]')?.value !== 'x64') {
      event.preventDefault();
      alert('Windows 首版仅支持 x64。');
      return;
    }
    const button = event.submitter;
    if (button) { button.disabled = true; button.textContent = '处理中…'; }
  });
});
document.querySelectorAll('[name="platform"]').forEach(select => {
  const syncPlatform = () => {
    const arch = select.form.querySelector('[name="arch"]');
    arch.querySelector('[value="arm64"]').disabled = select.value === 'win32';
    if (select.value === 'win32') arch.value = 'x64';
  };
  select.addEventListener('change', syncPlatform);
  syncPlatform();
});

function uploadErrorMessage(status, body) {
  if (status === 413) return '安装包超过服务器或反向代理的上传大小限制，请检查 Nginx 的 client_max_body_size。';
  if (status === 401) return '登录已失效，请重新登录后上传。';
  if (status === 403) return '页面验证已失效，请刷新页面后重新上传。';
  if (status === 502 || status === 504) return '服务器连接中断或处理超时，请检查后台服务和代理超时设置，然后刷新列表确认是否已保存。';
  let data;
  try { data = JSON.parse(body); } catch { /* Proxy error pages are not JSON. */ }
  if (typeof data?.error === 'string') return data.error;
  if (typeof data?.detail === 'string') return data.detail;
  return `上传失败（HTTP ${status}），请检查服务日志后重试。`;
}

document.querySelectorAll('form.upload').forEach(form => {
  const fileInput = form.querySelector('[name="package"]');
  const platform = form.querySelector('[name="platform"]');
  const arch = form.querySelector('[name="arch"]');
  const submit = form.querySelector('button[type="submit"]');
  const cancel = form.querySelector('[data-cancel-upload]');
  const feedback = form.querySelector('.upload-feedback');
  const progress = form.querySelector('progress');
  const status = form.querySelector('[data-upload-status]');
  let current = null;
  const show = (message, error = false) => {
    feedback.hidden = false;
    status.textContent = message;
    status.classList.toggle('is-error', error);
    status.setAttribute('role', error ? 'alert' : 'status');
  };
  fileInput.addEventListener('change', () => {
    const name = fileInput.files[0]?.name.toLowerCase() || '';
    if (name.endsWith('.exe')) platform.value = 'win32';
    else if (name.endsWith('.dmg')) platform.value = 'darwin';
    platform.dispatchEvent(new Event('change'));
    progress.value = 0;
    show(name.endsWith('.exe') ? '已识别为 Windows x64 安装包。' : '请选择对应的安装包平台和架构。');
  });
  cancel.addEventListener('click', () => current?.abort());
  form.addEventListener('submit', event => {
    event.preventDefault();
    if (current) return;
    const file = fileInput.files[0];
    if (!file) { show('请先选择安装包。', true); return; }
    if (!file.name.toLowerCase().endsWith(platform.value === 'win32' ? '.exe' : '.dmg')) {
      show('安装包格式与平台不符：Windows 请选择 EXE，macOS 请选择 DMG。', true); return;
    }
    if (platform.value === 'win32' && arch.value !== 'x64') {
      show('Windows 首版仅支持 x64。', true); return;
    }
    if (file.size > Number(form.dataset.maxBytes)) {
      show('安装包超过允许的上传大小，请调整服务器上传限制后重试。', true); return;
    }
    if (!file.size) { show('安装包不能为空。', true); return; }
    const data = new FormData(form);
    const xhr = new XMLHttpRequest();
    current = xhr;
    submit.disabled = true; submit.textContent = '上传中…'; cancel.hidden = false;
    for (const input of [fileInput, platform, arch]) input.disabled = true;
    progress.value = 0;
    show('正在上传安装包…');
    xhr.open('POST', form.action);
    xhr.setRequestHeader('Accept', 'application/json');
    xhr.timeout = 30 * 60 * 1000;
    xhr.upload.onprogress = event => {
      if (!event.lengthComputable) { progress.removeAttribute('value'); return; }
      const percent = Math.min(100, Math.round(event.loaded / event.total * 100));
      progress.value = percent;
      show(percent === 100 ? '上传完成，服务器正在校验并保存，请稍候…' : `正在上传 ${percent}% · ${(event.loaded / 1048576).toFixed(1)} / ${(event.total / 1048576).toFixed(1)} MB`);
    };
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        let result;
        try { result = JSON.parse(xhr.responseText); } catch { /* Unexpected login/proxy HTML. */ }
        if (result?.ok) { show('安装包上传成功。'); window.location.assign('/admin?uploaded=1'); return; }
        show('服务器返回了异常页面，请重新登录后重试，并刷新列表确认安装包是否已保存。', true);
      } else show(uploadErrorMessage(xhr.status, xhr.responseText), true);
    };
    xhr.onerror = () => show('网络连接失败，未收到服务器确认。请检查当前电脑是否能访问管理后台，并刷新列表确认后重试。', true);
    xhr.ontimeout = () => show('上传超时，请检查网络和代理超时设置，刷新列表确认后重试。', true);
    xhr.onabort = () => show('上传已取消；若刚才已传完，请刷新安装包列表确认保存状态。');
    xhr.onloadend = () => {
      current = null; submit.disabled = false; submit.textContent = '上传安装包'; cancel.hidden = true;
      for (const input of [fileInput, platform, arch]) input.disabled = false;
      platform.dispatchEvent(new Event('change'));
    };
    try { xhr.send(data); }
    catch { xhr.onloadend(); show('无法开始上传，请检查文件是否仍可读取，再重新选择安装包。', true); }
  });
});
