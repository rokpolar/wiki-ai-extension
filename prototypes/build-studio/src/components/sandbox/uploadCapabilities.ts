import type { StudioAuthStatus } from '../../api/studioApi';
import type { GptPluginAccountState } from '../../engine/domain/modelingPrompts';

export function uploadCapabilities(auth: StudioAuthStatus | null) {
  const authRequired = auth?.authRequired !== false;
  const verifiedUploader = !!auth?.authenticated && auth.canUpload;
  // Approved members publish immediately; pending accounts and logged-out browsers submit
  // .glb files to the review queue.
  const canPublish = !!auth?.canPublishImmediately;
  const pendingUploader = verifiedUploader && !canPublish && !!auth?.pending;
  const anonymousUploader = !!auth && !auth.authenticated && auth.canUpload && !!auth.anonymousUploadAllowed;
  const queueUploader = !canPublish && !!auth?.canUpload;
  // Server-side conversion stays login-only even when logged-out .glb submissions are allowed.
  const canConvert = auth
    ? auth.canConvert ?? ((auth.authenticated || auth.authRequired === false) && auth.canUpload)
    : false;
  const accountState: GptPluginAccountState = canPublish ? 'approved' : pendingUploader ? 'pending' : 'logged_out';
  return {
    authRequired, verifiedUploader, canPublish, pendingUploader, anonymousUploader, queueUploader,
    canConvert, accountState,
  };
}
