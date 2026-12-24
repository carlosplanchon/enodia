# Sign Enodia commits with GPG

The `main` branch only takes signed commits, so unsigned ones can keep a pull request from being merged. This is how to sign yours with GPG.

Run these commands from your Enodia clone with Git and GnuPG installed. Use a Git commit email that is verified on your GitHub account. GitHub also accepts the `noreply` address shown in your [email settings](https://github.com/settings/emails).

```bash
git config --get user.email
gpg --list-secret-keys --fingerprint
```

If Git shows a different email, set it for this clone with `git config --local user.email 'YOUR_VERIFIED_EMAIL'`. Use an existing signing key with that email or generate one with `gpg --full-generate-key`. Enter the same email when prompted and protect the key with a passphrase. Run `gpg --list-secret-keys --fingerprint` again if you created a key.

Set `fingerprint` to the full fingerprint of your key, with no spaces. These settings apply to this clone.

```bash
fingerprint='YOUR_FULL_KEY_FINGERPRINT'
git config --local gpg.format openpgp
git config --local user.signingkey "$fingerprint"
git config --local commit.gpgSign true
```

Export your public key and paste the entire block into [GitHub's GPG key settings](https://github.com/settings/gpg/new).

```bash
gpg --armor --export "$fingerprint"
```

Commit as usual. After your next commit, run `git verify-commit HEAD` to check the signature locally. After pushing, open the commit on GitHub and check for the **Verified** badge.

Commits you made before this are still unsigned. From the branch of your pull request, make them again, signed, on top of the current `main`. The last command replaces the ones you had already pushed.

```bash
git fetch https://github.com/carlosplanchon/enodia.git main
git rebase --force-rebase FETCH_HEAD
git push --force-with-lease
```

If GnuPG cannot prompt for your passphrase in a terminal, run `export GPG_TTY="$(tty)"` from that terminal and retry the commit.
