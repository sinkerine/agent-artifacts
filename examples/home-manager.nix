{ inputs, ... }: {
  imports = [ inputs.agent-artifacts.homeManagerModules.default ];
  services.agent-artifacts = {
    enable = true;
    bindAddress = "127.0.0.1";
    port = 4317;
    publicUrl = "https://artifacts.example.test/artifacts/";
    serviceUrl = "http://127.0.0.1:4317/artifacts/";
    enablePiExtension = false; # Opt in only after reviewing trusted-code behavior.
    enablePiSkill = false;
    enableHermesPlugin = false;
  };
}
