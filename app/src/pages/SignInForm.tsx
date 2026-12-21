import { useState } from "react";
import { errorText } from "../backend";

type Props = {
  initialId: string;
  adp: boolean;
  cta: string;
  onSignIn: (appleId: string, adp: boolean) => Promise<void>;
};

export function SignInForm({ initialId, adp: initialAdp, cta, onSignIn }: Props) {
  const [id, setId] = useState(initialId);
  const [adp, setAdp] = useState(initialAdp);
  const [error, setError] = useState<string | null>(null);
  const [opened, setOpened] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      await onSignIn(id.trim(), adp);
      setOpened(true);
    } catch (err) {
      setError(errorText(err));
    }
  };

  return (
    <form className="signin" onSubmit={submit}>
      <label className="field">
        <span className="label">Apple Account email</span>
        <input type="email" value={id} onChange={(e) => setId(e.target.value)} placeholder="name@example.com" autoComplete="username" required />
      </label>
      <label className="check">
        <input type="checkbox" checked={adp} onChange={(e) => setAdp(e.target.checked)} />
        <span>My account uses Advanced Data Protection</span>
      </label>
      <p className="hint">
        Arbor opens a sign-in window. Type your password and the code Apple sends you there; Arbor never sees the
        code. With Advanced Data Protection, first turn on "Access iCloud Data on the Web" on your iPhone.
      </p>
      <div className="actions">
        <button className="btn" type="submit">{cta}</button>
      </div>
      {opened && <p className="hint ok-text">The sign-in window is open. Come back here when it says you're signed in.</p>}
      {error && <div className="note bad">{error}</div>}
    </form>
  );
}
