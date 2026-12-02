(() => {
  const get = id => document.getElementById(id);
  const dialog = get('llmSettings');
  const provider = get('llmProvider');
  const model = get('llmModel');
  const key = get('llmKey');
  const save = get('settingsSave');
  let saved;
  let generation = 0;

  function message(text, error = false) {
    get('settingsMessage').textContent = text;
    get('settingsMessage').classList.toggle('error', error);
  }
  function fillProvider() {
    const registered = saved.configured.includes(provider.value);
    model.value = saved.provider === provider.value ? saved.model : '';
    key.value = '';
    key.required = !registered;
    key.placeholder = registered ? '변경할 때만 입력' : 'API 키 입력';
    get('llmKeyStatus').textContent = registered ? '· 등록됨' : '· 미등록';
  }
  function busy(on) {
    get('settingsFields').disabled = on;
    save.disabled = on;
  }
  get('llmSettingsButton').addEventListener('click', async () => {
    const request = ++generation;
    dialog.showModal();
    busy(true);
    message('설정을 불러오는 중…');
    try {
      const result = await api('/api/llm-settings');
      if (request !== generation) return;
      saved = result;
      provider.value = saved.provider;
      fillProvider();
      message('');
      busy(false);
    } catch {
      if (request === generation) message('설정을 불러오지 못했습니다. 서버 버전을 확인하세요.', true);
    }
  });
  provider.addEventListener('change', () => { fillProvider(); message(''); });
  get('settingsClose').addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => { generation++; key.value = ''; });
  get('settingsForm').addEventListener('input', () => message(''));
  get('settingsForm').addEventListener('submit', async event => {
    event.preventDefault();
    if (save.disabled) return;
    const request = generation;
    busy(true);
    message('저장 중…');
    try {
      const result = await api('/api/llm-settings', {
        method: 'POST',
        body: JSON.stringify({provider: provider.value, model: model.value.trim(), api_key: key.value.trim()})
      });
      if (request !== generation) return;
      saved = result;
      fillProvider();
      message('설정을 저장했습니다.');
    } catch (error) {
      if (request === generation) message(error.message, true);
    } finally {
      if (request === generation) busy(false);
    }
  });
})();
