/** GitHub connection and local repositories (Module 3). */
export { githubApi as githubService, localReposApi as localReposService } from '../../persistence/api/endpoints/repositories'
export { SINGLE_UPLOAD_BYTES } from '../../persistence/api/endpoints/repositories'
export { announceGitHubConnected, onGitHubConnectedElsewhere } from '../../persistence/storage/githubSignal'
