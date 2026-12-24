import { useState } from 'react'
import { Button, cx } from '../ui'
import { inputCls } from './Builder'

/**
 * Local use only. An analysis is confirmed by a person, so the browser tab signs in with the code printed where the server
 * was started. Programs that only reach the server, such as a connected assistant, do not have it.
 */
export function SignIn({ busy, error, onSignIn, extra }: { busy: boolean; error: string; onSignIn: (key: string) => void; extra?: React.ReactNode }) {
  const [key, setKey] = useState('')
  return (
    <form
      className="grid gap-3 border-t border-line pt-4"
      data-testid="sign-in"
      onSubmit={(e) => { e.preventDefault(); if (key.trim()) onSignIn(key.trim()) }}
    >
      <label className="grid gap-2 text-[15px]" htmlFor="approval-code">
        <b className="font-semibold">Sign in to confirm</b>
        <span className="text-ink-2">Enter the code printed in the terminal where ProcessGuard was started. Each browser tab is asked once, until ProcessGuard is started again.</span>
      </label>
      <div className="flex flex-wrap items-center gap-3">
        <input id="approval-code" type="password" autoComplete="off" className={cx(inputCls, 'num max-w-xs')} value={key} onChange={(e) => setKey(e.target.value)} />
        <Button type="submit" disabled={busy || !key.trim()} data-testid="sign-in-submit">Sign in</Button>
        {extra}
        {error && <span role="alert" className="text-sm font-medium text-fail">{error}</span>}
      </div>
    </form>
  )
}
