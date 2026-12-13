self: { config, lib, pkgs, ... }: let
  inherit (lib) mkOption mkEnableOption types;
  cfg = config.services.agent-artifacts;
  configPath = "${config.xdg.configHome}/agent-artifacts/config.json";
in {
  options.services.agent-artifacts = {
    enable = mkEnableOption "Agent artifacts";
    mode = mkOption {
      type = types.enum [ "standalone" "server" "client" ];
      default = "standalone";
      description = "standalone/server run the local service; client only configures adapters to publish to serviceUrl on another host.";
    };
    package = mkOption { type = types.package; default = self.packages.${pkgs.stdenv.hostPlatform.system}.default; };
    bindAddress = mkOption { type = types.str; default = "127.0.0.1"; };
    port = mkOption { type = types.port; default = 4317; };
    publicUrl = mkOption { type = types.str; default = "http://127.0.0.1:4317"; };
    serviceUrl = mkOption { type = types.nullOr types.str; default = null; };
    dataDir = mkOption { type = types.str; default = "${config.xdg.dataHome}/agent-artifacts"; };
    workDir = mkOption { type = types.str; default = "${config.xdg.stateHome}/agent-artifacts/work"; };
    limits = mkOption { type = types.attrsOf types.ints.positive; default = { maxFiles = 100; maxTotalBytes = 10485760; maxFileBytes = 5242880; buildTimeoutMs = 30000; }; };
    enablePiExtension = mkEnableOption "link only the Pi artifacts extension";
    enablePiSkill = mkEnableOption "link only the shared agent-artifacts skill for Pi";
    enableHermesPlugin = mkEnableOption "link only the Hermes agent-artifacts plugin";
  };
  config = lib.mkIf cfg.enable {
    assertions = [{
      assertion = cfg.mode != "client" || cfg.serviceUrl != null;
      message = "services.agent-artifacts.serviceUrl must be set when mode = \"client\".";
    }];
    home.packages = [ cfg.package ];
    xdg.configFile."agent-artifacts/config.json".text = builtins.toJSON ({ schemaVersion = 1; inherit (cfg) bindAddress port publicUrl dataDir workDir limits; } // lib.optionalAttrs (cfg.serviceUrl != null) { inherit (cfg) serviceUrl; });
    home.sessionVariables.AGENT_ARTIFACTS_CONFIG = configPath;
    home.file = lib.mkMerge [
      (lib.mkIf cfg.enablePiExtension {
        ".pi/agent/extensions/agent-artifacts".source = "${cfg.package}/lib/agent-artifacts/dist/extensions";
      })
      (lib.mkIf cfg.enablePiSkill {
        ".pi/agent/skills/agent-artifacts".source = "${cfg.package}/lib/agent-artifacts/skills/agent-artifacts";
      })
      (lib.mkIf cfg.enableHermesPlugin {
        ".hermes/plugins/agent-artifacts".source = "${cfg.package}/lib/agent-artifacts/hermes-plugin";
      })
    ];
    systemd.user.services.agent-artifacts = lib.mkIf (cfg.mode != "client") {
      Unit.Description = "Agent artifacts";
      Service = { ExecStart = "${cfg.package}/bin/agent-artifacts serve --config ${configPath}"; Restart = "on-failure"; };
      Install.WantedBy = [ "default.target" ];
    };
  };
}
