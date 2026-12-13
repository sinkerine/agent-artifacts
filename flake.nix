{
  description = "Immutable agent artifacts service, viewer, Pi extension, and Hermes plugin";
  inputs.nixpkgs.url = "github:NixOS/nixpkgs/1c89083e451e891152365b799595cf7790a43325";
  inputs.home-manager = { url = "github:nix-community/home-manager"; inputs.nixpkgs.follows = "nixpkgs"; };
  outputs = { self, nixpkgs, home-manager }: let
    system = "x86_64-linux";
    pkgs = import nixpkgs { inherit system; };
    python3WithYaml = pkgs.python3.withPackages (ps: [ ps.pyyaml ]);
    # A path source includes newly authored files without changing the Git index.
    source = builtins.path { path = ./.; name = "agent-artifacts-source"; filter = path: type:
      !(builtins.elem (baseNameOf path) [ ".git" ".pi" "node_modules" "dist" "coverage" ".artifacts-checks" "test-results" "playwright-report" "result" "__pycache__" ".pytest_cache" ]); };
    nodeModules = pkgs.importNpmLock.buildNodeModules { npmRoot = source; nodejs = pkgs.nodejs_22; };
    package = pkgs.stdenvNoCC.mkDerivation {
      AGENT_ARTIFACTS_MV = "${pkgs.coreutils}/bin/mv";
      pname = "agent-artifacts"; version = "0.1.0"; src = source;
      nativeBuildInputs = [ pkgs.nodejs_22 pkgs.makeWrapper ];
      buildPhase = ''ln -s ${nodeModules}/node_modules node_modules; npm run build'';
      installPhase = ''
        mkdir -p $out/lib/agent-artifacts $out/bin
        cp -r dist package.json $out/lib/agent-artifacts/
        cp -r adapters/hermes/agent_artifacts $out/lib/agent-artifacts/hermes-plugin
        mkdir -p $out/lib/agent-artifacts/skills/agent-artifacts $out/lib/agent-artifacts/hermes-plugin/skills/agent-artifacts
        cp skills/agent-artifacts/SKILL.md $out/lib/agent-artifacts/skills/agent-artifacts/SKILL.md
        cp skills/agent-artifacts/SKILL.md $out/lib/agent-artifacts/hermes-plugin/skills/agent-artifacts/SKILL.md
        ln -s ${nodeModules}/node_modules $out/lib/agent-artifacts/node_modules
        makeWrapper ${pkgs.nodejs_22}/bin/node $out/bin/agent-artifacts --add-flags $out/lib/agent-artifacts/dist/service/cli.js --prefix PATH : ${pkgs.lib.makeBinPath [ pkgs.util-linux pkgs.coreutils ]}
      '';
    };
  in {
    packages.${system}.default = package;
    devShells.${system}.default = pkgs.mkShell {
      packages = [ pkgs.nodejs_22 pkgs.util-linux pkgs.chromium pkgs.playwright-driver.browsers pkgs.dejavu_fonts pkgs.biome python3WithYaml ];
      PLAYWRIGHT_BROWSERS_PATH = "${pkgs.playwright-driver.browsers}";
      PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD = "1";
      AGENT_ARTIFACTS_CHROMIUM = "${pkgs.chromium}/bin/chromium";
      BIOME_BINARY = "${pkgs.biome}/bin/biome";
      shellHook = ''ln -sfn ${nodeModules}/node_modules node_modules'';
    };
    homeManagerModules.default = import ./nix/home-manager.nix self;
    checks.${system} = {
      package = package;
      module = let
        evaluate = settings: extra: home-manager.lib.homeManagerConfiguration {
          inherit pkgs;
          modules = [ self.homeManagerModules.default { home.username = "fixture"; home.homeDirectory = "/home/fixture"; home.stateVersion = "25.11"; services.agent-artifacts = settings; } extra ];
        };
        alternatePackage = pkgs.runCommand "agent-artifacts-alternate-package" {} ''
          mkdir -p $out/bin $out/lib/agent-artifacts/dist $out/lib/agent-artifacts/skills
          ln -s ${package}/bin/agent-artifacts $out/bin/agent-artifacts
          ln -s ${package}/lib/agent-artifacts/dist/extensions $out/lib/agent-artifacts/dist/extensions
          ln -s ${package}/lib/agent-artifacts/skills/agent-artifacts $out/lib/agent-artifacts/skills/agent-artifacts
          ln -s ${package}/lib/agent-artifacts/hermes-plugin $out/lib/agent-artifacts/hermes-plugin
        '';
        overriddenLimits = { maxFiles = 8; maxTotalBytes = 8192; maxFileBytes = 1024; buildTimeoutMs = 1234; };
        disabled = (evaluate {} {}).config;
        enabled = (evaluate { enable = true; enablePiExtension = true; enablePiSkill = true; enableHermesPlugin = true; package = alternatePackage; port = 9876; publicUrl = "https://example.test/artifacts"; serviceUrl = "http://127.0.0.1:9876/artifacts"; bindAddress = "::1"; dataDir = "/tmp/data"; workDir = "/tmp/work"; limits = overriddenLimits; } { xdg.configHome = "/home/fixture/custom-config"; }).config;
        noExtension = (evaluate { enable = true; } {}).config;
        client = (evaluate { enable = true; mode = "client"; enablePiExtension = true; publicUrl = "https://server.test"; serviceUrl = "https://server.test"; } {}).config;
        clientConfig = builtins.fromJSON client.xdg.configFile."agent-artifacts/config.json".text;
        clientMissingUrl = evaluate { enable = true; mode = "client"; } {};
        generated = builtins.fromJSON enabled.xdg.configFile."agent-artifacts/config.json".text;
        defaults = builtins.fromJSON noExtension.xdg.configFile."agent-artifacts/config.json".text;
        expectedConfigPath = "/home/fixture/custom-config/agent-artifacts/config.json";
      in assert !(disabled.systemd.user.services ? agent-artifacts);
         assert !(disabled.xdg.configFile ? "agent-artifacts/config.json");
         assert !(disabled.home.file ? ".pi/agent/extensions/agent-artifacts");
         assert !(disabled.home.file ? ".pi/agent/skills/agent-artifacts");
         assert !(disabled.home.file ? ".hermes/plugins/agent-artifacts");
         assert !(disabled.home.sessionVariables ? AGENT_ARTIFACTS_CONFIG);
         assert !(pkgs.lib.elem package disabled.home.packages);
         assert !(noExtension.home.file ? ".pi/agent/extensions/agent-artifacts");
         assert !(noExtension.home.file ? ".pi/agent/skills/agent-artifacts");
         assert !(noExtension.home.file ? ".hermes/plugins/agent-artifacts");
         assert noExtension.services.agent-artifacts.package == package;
         assert pkgs.lib.elem package noExtension.home.packages;
         assert defaults == { schemaVersion = 1; bindAddress = "127.0.0.1"; port = 4317; publicUrl = "http://127.0.0.1:4317"; dataDir = "/home/fixture/.local/share/agent-artifacts"; workDir = "/home/fixture/.local/state/agent-artifacts/work"; limits = { maxFiles = 100; maxTotalBytes = 10485760; maxFileBytes = 5242880; buildTimeoutMs = 30000; }; };
         assert noExtension.systemd.user.services.agent-artifacts.Service.ExecStart == [ "${package}/bin/agent-artifacts serve --config /home/fixture/.config/agent-artifacts/config.json" ];
         assert generated == { schemaVersion = 1; port = 9876; bindAddress = "::1"; publicUrl = "https://example.test/artifacts"; serviceUrl = "http://127.0.0.1:9876/artifacts"; dataDir = "/tmp/data"; workDir = "/tmp/work"; limits = overriddenLimits; };
         assert !(generated ? tokenFile);
         assert !(client.systemd.user.services ? agent-artifacts);
         assert clientConfig.serviceUrl == "https://server.test" && clientConfig.publicUrl == "https://server.test";
         assert client.home.file ? ".pi/agent/extensions/agent-artifacts";
         assert client.home.sessionVariables ? AGENT_ARTIFACTS_CONFIG;
         assert !(builtins.tryEval clientMissingUrl.activationPackage.drvPath).success;
         assert noExtension.services.agent-artifacts.mode == "standalone";
         assert alternatePackage != package;
         assert enabled.services.agent-artifacts.package == alternatePackage;
         assert pkgs.lib.elem alternatePackage enabled.home.packages;
         assert enabled.home.sessionVariables.AGENT_ARTIFACTS_CONFIG == expectedConfigPath;
         assert enabled.systemd.user.services.agent-artifacts.Service.ExecStart == [ "${alternatePackage}/bin/agent-artifacts serve --config ${expectedConfigPath}" ];
         assert enabled.systemd.user.services.agent-artifacts.Service.Restart == "on-failure";
         assert enabled.systemd.user.services.agent-artifacts.Install.WantedBy == [ "default.target" ];
         assert enabled.home.file.".pi/agent/extensions/agent-artifacts".source == "${alternatePackage}/lib/agent-artifacts/dist/extensions";
         assert enabled.home.file.".pi/agent/skills/agent-artifacts".source == "${alternatePackage}/lib/agent-artifacts/skills/agent-artifacts";
         assert enabled.home.file.".hermes/plugins/agent-artifacts".source == "${alternatePackage}/lib/agent-artifacts/hermes-plugin";
         pkgs.runCommand "agent-artifacts-module-check" {} ''
           test -x ${package}/bin/agent-artifacts
           test -x ${alternatePackage}/bin/agent-artifacts
           test -f ${alternatePackage}/lib/agent-artifacts/dist/extensions/index.js
           test -f ${alternatePackage}/lib/agent-artifacts/skills/agent-artifacts/SKILL.md
           test -f ${alternatePackage}/lib/agent-artifacts/hermes-plugin/plugin.yaml
           test -f ${alternatePackage}/lib/agent-artifacts/hermes-plugin/skills/agent-artifacts/SKILL.md
           cmp -s ${package}/lib/agent-artifacts/skills/agent-artifacts/SKILL.md ${package}/lib/agent-artifacts/hermes-plugin/skills/agent-artifacts/SKILL.md
           touch $out
         '';
    };
  };
}
