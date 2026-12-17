// Copy to config.js for local testing (config.js is git-ignored).
// On Amplify, config.js is written at build time from the branch's
// environment variables, which the SAM stack sets (see amplify.yml).
window.ONWARD_CONFIG = {
  apiUrl: "https://xxxxxxxxxx.execute-api.eu-west-1.amazonaws.com",
  userPoolId: "eu-west-1_XXXXXXXXX",
  clientId: "xxxxxxxxxxxxxxxxxxxxxxxxxx",
  region: "eu-west-1",
};
