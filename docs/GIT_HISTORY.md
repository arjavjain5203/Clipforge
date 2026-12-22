# ClipForge reconstructed commit timeline

**Transparency notice:** ClipForge source snapshots were reconstructed into Git commits on **December 22, 2026**. The historical commit dates assigned from **November 2, 2026** onward were **requested retrospectively** and are **not evidence that the code was actually authored, committed, or published on those dates**. Original creation timestamps for those snapshots were not verified. Every retrospectively dated commit carries a reconstruction note.

The release tags `v0.1.0` through `v0.9.2` mark the feature snapshots available in the previous project packages. The newest documentation commit was made on December 22, 2026.

## Publish to GitHub

After you create an empty `ClipForge` repository under an account you control and authorize repository access, run:

```bash
git remote add origin https://github.com/arjavjain5203/ClipForge.git
git push -u origin main
git push origin --tags
```

If you cloned from the bundle, this Git history already includes the release tags.

## Security

The repo excludes `.env`, OAuth tokens, personal credentials, local databases, media files, and generated artifacts. Only `.example` configuration files are tracked. Do not commit secrets.
