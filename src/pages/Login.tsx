import { useState, type FormEvent } from 'react';
import { Button, ErrorText, Field, Input, Notice } from '../components/ui';
import { demoMode } from '../demo';
import { DEMO_OWNER_EMAIL, DEMO_STAFF_EMAIL } from '../demo/accounts';
import { friendlyError, supabase } from '../lib/supabase';

export function LoginPage() {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [info, setInfo] = useState('');
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError('');
    const { error } = await supabase.auth.signInWithPassword({ email: email.trim(), password });
    setBusy(false);
    if (error) setError(error.message === 'Invalid login credentials' ? 'Wrong email or password.' : friendlyError(error));
  };

  const reset = async () => {
    if (!email.trim()) {
      setError('Enter your email first.');
      return;
    }
    setError('');
    const { error } = await supabase.auth.resetPasswordForEmail(email.trim(), { redirectTo: window.location.origin });
    if (error) setError(friendlyError(error));
    else setInfo('If that email has an account, a reset link is on its way.');
  };

  const demoSignIn = async (demoEmail: string) => {
    setBusy(true);
    setError('');
    const { error } = await supabase.auth.signInWithPassword({ email: demoEmail, password: 'demo' });
    setBusy(false);
    if (error) setError(friendlyError(error));
  };

  return (
    <div className="flex min-h-dvh items-center justify-center bg-slate-900 px-4">
      <form onSubmit={submit} className="w-full max-w-sm space-y-4 rounded-2xl bg-white p-6 shadow-xl">
        <div>
          <h1 className="text-xl font-semibold">Fleet Manager</h1>
          <p className="text-sm text-slate-500">Sign in with the account the owner gave you.</p>
        </div>
        {demoMode && (
          <div className="space-y-2 rounded-xl bg-amber-50 p-3 text-sm text-amber-950 ring-1 ring-amber-200">
            <p>
              <strong>Demo.</strong> Sample data lives only in this browser. Try both roles: staff cannot see the map,
              alerts, rates or the audit log.
            </p>
            <div className="flex gap-2">
              <Button type="button" disabled={busy} onClick={() => demoSignIn(DEMO_OWNER_EMAIL)} className="flex-1">
                Owner
              </Button>
              <Button type="button" disabled={busy} onClick={() => demoSignIn(DEMO_STAFF_EMAIL)} className="flex-1">
                Staff
              </Button>
            </div>
          </div>
        )}
        <Field label="Email">
          <Input type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
        </Field>
        <Field label="Password">
          <Input type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
        </Field>
        <ErrorText>{error}</ErrorText>
        {info && <Notice>{info}</Notice>}
        <Button type="submit" disabled={busy} className="w-full">
          {busy ? 'Signing in…' : 'Sign in'}
        </Button>
        <button type="button" onClick={reset} className="w-full text-center text-sm text-slate-600 underline">
          Forgot password?
        </button>
      </form>
    </div>
  );
}

/** Shown after an invite or reset link, before anything else. */
export function SetPasswordPage({ onDone }: { onDone: () => void }) {
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (password.length < 10) return setError('Use at least 10 characters.');
    if (password !== confirm) return setError('The two passwords do not match.');
    setBusy(true);
    const { error } = await supabase.auth.updateUser({ password });
    setBusy(false);
    if (error) setError(friendlyError(error));
    else onDone();
  };

  return (
    <div className="flex min-h-dvh items-center justify-center bg-slate-900 px-4">
      <form onSubmit={submit} className="w-full max-w-sm space-y-4 rounded-2xl bg-white p-6 shadow-xl">
        <h1 className="text-xl font-semibold">Choose a password</h1>
        <Field label="New password" hint="At least 10 characters.">
          <Input type="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />
        </Field>
        <Field label="Repeat password">
          <Input type="password" autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} />
        </Field>
        <ErrorText>{error}</ErrorText>
        <Button type="submit" disabled={busy} className="w-full">Save password</Button>
      </form>
    </div>
  );
}
