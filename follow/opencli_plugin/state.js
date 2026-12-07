// opencli igfollow state <username>
// Opens the profile page (this is the "look at the profile" step) and reads, without changing anything,
// whether the signed-in account already follows it, has a pending request, and whether it is private.
// Only GET requests. Installed with:  opencli plugin install "<this folder>"
import { cli } from '@jackwener/opencli/registry';
import { AuthRequiredError, CommandExecutionError } from '@jackwener/opencli/errors';

const SCRIPT = (username) => `(async () => {
  const username = ${JSON.stringify(username)};
  const opts = { credentials: 'include', headers: { 'X-IG-App-ID': '936619743392459' } };
  function fail(message, code) { const e = new Error(message); if (code) e.code = code; throw e; }
  async function readJson(r, label) {
    let text;
    try { text = await r.text(); } catch { fail(label + ' response body could not be read'); }
    let data;
    try { data = JSON.parse(text); } catch {
      const html = /^\\s*</.test(text);
      if (html && /challenge_required|checkpoint|captcha|login_required|accounts\\/login/i.test(text)) fail(label + ' returned a login/challenge page', 'AUTH_REQUIRED');
      fail(label + (html ? ' returned HTML instead of JSON' : ' returned invalid JSON') + ' (HTTP ' + r.status + ')');
    }
    if (!data || typeof data !== 'object') fail(label + ' returned malformed JSON');
    if (data.status === 'fail' || data.message === 'login_required' || data.challenge) {
      const m = String(data.message || 'API failure');
      fail(label + ': ' + m, /login_required|challenge|checkpoint/.test(m) || data.challenge ? 'AUTH_REQUIRED' : undefined);
    }
    return data;
  }
  function httpFail(r, label) {
    if (r.status === 404) fail('User not found: ' + username, 'NOT_FOUND');
    if (r.status === 401) fail('HTTP 401 - make sure you are logged in to Instagram', 'AUTH_REQUIRED');
    fail(label + ' failed: HTTP ' + r.status);
  }
  const bool = (v) => (typeof v === 'boolean' ? v : null);
  let id = '', priv = null, following = null, requested = null, posts = null, name = username;

  const r1 = await fetch('https://www.instagram.com/api/v1/users/web_profile_info/?username=' + encodeURIComponent(username), opts);
  if (r1.status === 404) fail('User not found: ' + username, 'NOT_FOUND');
  if (r1.ok) {
    const u = (await readJson(r1, 'Instagram web_profile_info'))?.data?.user;
    if (!u || typeof u !== 'object') fail('User not found: ' + username, 'NOT_FOUND');
    id = String(u.id || '');
    name = u.username || username;
    priv = bool(u.is_private);
    following = bool(u.followed_by_viewer);
    requested = bool(u.requested_by_viewer);
    posts = u.edge_owner_to_timeline_media?.count ?? null;
  } else if (r1.status !== 400) {
    httpFail(r1, 'Instagram web_profile_info');
  }
  if (!id) {
    // web_profile_info answers HTTP 400 for some business accounts: resolve the id from the feed instead.
    const r2 = await fetch('https://www.instagram.com/api/v1/feed/user/' + encodeURIComponent(username) + '/username/?count=1', opts);
    if (!r2.ok) httpFail(r2, 'Instagram feed-by-username');
    const pk = (await readJson(r2, 'Instagram feed-by-username'))?.user?.pk;
    id = pk == null ? '' : String(pk);
    if (!/^\\d+$/.test(id)) fail('User not found: ' + username, 'NOT_FOUND');
    const r3 = await fetch('https://www.instagram.com/api/v1/users/' + id + '/info/', opts);
    if (r3.ok) {
      const u = (await readJson(r3, 'Instagram users info'))?.user || {};
      name = u.username || name;
      if (priv === null) priv = bool(u.is_private);
      if (posts === null && typeof u.media_count === 'number') posts = u.media_count;
    }
  }
  if (following === null || requested === null) {
    // The direct answer to "do I follow them?"
    const r4 = await fetch('https://www.instagram.com/api/v1/friendships/show/' + id + '/', opts);
    if (!r4.ok) httpFail(r4, 'Instagram friendships/show');
    const f = await readJson(r4, 'Instagram friendships/show');
    if (following === null) following = bool(f.following);
    if (requested === null) requested = bool(f.outgoing_request);
    if (priv === null) priv = bool(f.is_private);
  }
  if (following === null) fail('Instagram did not say whether you follow @' + username);
  return [{ username: name, user_id: id, following, requested: requested === true, private: priv === true, posts }];
})()`;

cli({
    site: 'igfollow',
    name: 'state',
    access: 'read',
    description: 'Do I already follow this Instagram account? (opens the profile; read-only)',
    domain: 'www.instagram.com',
    args: [{ name: 'username', required: true, positional: true, help: 'Instagram username' }],
    columns: ['username', 'following', 'requested', 'private', 'posts', 'user_id'],
    browser: true,
    navigateBefore: false,
    func: async (page, kwargs) => {
        const username = String(kwargs.username).replace(/^@/, '');
        await page.goto(`https://www.instagram.com/${encodeURIComponent(username)}/`);
        let result;
        try {
            result = await page.evaluate(`(async () => {
                try { return { rows: await (${SCRIPT(username)}) }; }
                catch (error) { return { failure: { code: error.code, message: String(error.message || error) } }; }
            })()`);
        } catch {
            throw new CommandExecutionError('Instagram page request failed (network or browser context)');
        }
        if (result && typeof result === 'object' && 'session' in result && 'data' in result) result = result.data;
        const f = result?.failure;
        if (f) {
            if (f.code === 'AUTH_REQUIRED') throw new AuthRequiredError('www.instagram.com', f.message);
            if (f.code === 'NOT_FOUND') throw new CommandExecutionError(f.message);  // "User not found: x"
            throw new CommandExecutionError(f.message);
        }
        if (!Array.isArray(result?.rows)) throw new CommandExecutionError('Instagram returned an invalid read result');
        return result.rows;
    },
});
