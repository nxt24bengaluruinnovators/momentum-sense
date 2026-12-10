// Copied to config.js by scripts/deploy_inbox.py with real, non-secret ids (a Cognito client id and an
// API Gateway URL are not secrets; there is no client secret here because the inbox app client is public).
window.MS_CONFIG = {
  apiBase: "https://<api-id>.execute-api.us-west-2.amazonaws.com",
  cognitoRegion: "us-west-2",
  cognitoClientId: "<ms-inbox-client-id>",
};
