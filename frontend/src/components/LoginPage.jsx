// src/components/LoginPage.jsx
// Signs in against Cognito; the role comes from the account's custom:role attribute, never from this form.
// Under `npm run dev` with no Cognito settings it asks for a name and a role instead, for the local API server.
import React, { useEffect, useState } from 'react';
import { Flame, User, KeyRound, ShieldCheck, AlertCircle } from 'lucide-react';
import { ROLES, CONFIGURED, DEV_AUTH, signIn, devSignIn, fetchRoleNames } from '../services/radarApi';
import { Tilt3DCard } from './Tilt3D';

const INPUT =
  'w-full bg-black/45 border border-white/15 rounded-xl pl-10 pr-3.5 py-2.5 text-xs text-white focus:outline-none focus:border-[#FF6B00]';
const LABEL = 'block text-[10px] font-bold uppercase tracking-wider text-[#B8A394] mb-1.5';

export default function LoginPage({ onVerified }) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [role, setRole] = useState(ROLES[1]);
  const [roleNames, setRoleNames] = useState({ roles: ROLES, signerRoles: [] });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(
    CONFIGURED ? '' : 'This build has no API or Cognito settings. Set them in frontend/.env.local (see .env.example) and rebuild.'
  );

  useEffect(() => {
    if (!DEV_AUTH) return;
    fetchRoleNames()
      .then(setRoleNames)
      .catch(() => setError('Local API not reachable. Start it with: python src/inbox_api.py --serve 8501'));
  }, []);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    setLoading(true);
    try {
      onVerified(DEV_AUTH ? devSignIn({ name: username, role }) : await signIn({ username, password }));
    } catch (err) {
      setError(err.message || 'Sign-in failed.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center px-4 py-10 relative overflow-hidden">
      {/* Ambient Fiery Halo */}
      <div className="pointer-events-none absolute -top-32 w-[520px] h-[520px] rounded-full bg-gradient-to-tr from-[#FF2E1F]/20 via-[#FF7A00]/15 to-transparent blur-3xl" />

      <div className="w-full max-w-md">
        <Tilt3DCard heatLevel="WARM" className="p-8 space-y-6">
          <div className="text-center space-y-2">
            <div className="w-14 h-14 rounded-2xl bg-gradient-to-br from-[#FF3B1D] to-[#FF8A00] text-white flex items-center justify-center mx-auto shadow-[0_10px_25px_rgba(255,72,20,0.5)]">
              <Flame className="w-7 h-7 fill-yellow-200 animate-flame" />
            </div>
            <div className="inline-flex items-center gap-1.5 text-[10px] font-black uppercase tracking-widest px-3 py-0.5 rounded-full bg-[#FF6B00]/15 text-[#FF9E44] border border-[#FF6B00]/30">
              Roast Republic • Competitive War Room
            </div>
            <h1 className="text-2xl font-black tracking-tight text-white">Rival Radar</h1>
            <p className="text-xs text-[#B8A394]">
              Sign in so every Accept &amp; Reject decision is stamped into the audit trail.
            </p>
          </div>

          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <label htmlFor="login-username" className={LABEL}>
                {DEV_AUTH ? 'Your name' : 'Username'}
              </label>
              <div className="relative">
                <User className="w-4 h-4 text-[#8E786A] absolute left-3.5 top-3" />
                <input
                  id="login-username"
                  type="text"
                  required
                  autoComplete="username"
                  placeholder={DEV_AUTH ? 'e.g., Uma' : 'e.g., director-of-marketing.uma'}
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  className={INPUT}
                />
              </div>
            </div>

            {DEV_AUTH ? (
              <div>
                <label htmlFor="login-role" className={LABEL}>
                  Role (local server only)
                </label>
                <select
                  id="login-role"
                  value={role}
                  onChange={(e) => setRole(e.target.value)}
                  className="w-full bg-black/65 border border-white/15 rounded-xl px-3.5 py-2.5 text-xs text-white focus:outline-none focus:border-[#FF6B00]"
                >
                  <optgroup label="Cost approvers (Rule R01)">
                    {roleNames.roles.map((r) => (
                      <option key={r} value={r}>
                        {r}
                      </option>
                    ))}
                  </optgroup>
                  {roleNames.signerRoles.length > 0 && (
                    <optgroup label="Sign-off parties">
                      {roleNames.signerRoles.map((r) => (
                        <option key={r} value={r}>
                          {r}
                        </option>
                      ))}
                    </optgroup>
                  )}
                </select>
              </div>
            ) : (
              <div>
                <label htmlFor="login-password" className={LABEL}>
                  Password
                </label>
                <div className="relative">
                  <KeyRound className="w-4 h-4 text-[#8E786A] absolute left-3.5 top-3" />
                  <input
                    id="login-password"
                    type="password"
                    required
                    autoComplete="current-password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    className={INPUT}
                  />
                </div>
              </div>
            )}

            {error && (
              <div className="flex items-center gap-2 text-xs text-[#FF8A9B] bg-[#FF1E42]/15 border border-[#FF1E42]/40 rounded-xl p-3">
                <AlertCircle className="w-4 h-4 shrink-0" />
                <span>{error}</span>
              </div>
            )}

            <button
              type="submit"
              disabled={loading || !CONFIGURED}
              className="w-full flex items-center justify-center gap-2 bg-gradient-to-r from-[#FF3B1D] to-[#FF7A00] hover:brightness-110 disabled:opacity-40 text-white font-extrabold text-xs py-3.5 rounded-xl shadow-[0_8px_24px_rgba(255,68,0,0.45)] transition cursor-pointer"
            >
              <ShieldCheck className="w-4 h-4" />
              <span>{loading ? 'Signing in...' : 'Sign In & Enter War Room'}</span>
            </button>

            {DEV_AUTH && (
              <p className="text-[10px] text-center text-[#9C887B]">
                Local mode: no Cognito settings found, talking to the dev API on port 8501.
              </p>
            )}
          </form>
        </Tilt3DCard>
      </div>
    </div>
  );
}
