{ config, lib, pkgs, ... }:

let
  cfg = config.services.speedtracker;

  # The app is plain-stdlib Python, so a copy in the Nix store is enough.
  # Editing the project requires a `nixos-rebuild switch` to pick up changes.
  appSrc = lib.cleanSource ../.;

  defaultPackage = pkgs.runCommand "speedtracker" { } ''
    mkdir -p $out
    cp -r ${appSrc}/speedtracker $out/
    cp -r ${appSrc}/collector $out/
    cp -r ${appSrc}/webapp $out/
  '';

  stateDir = "/var/lib/speedtracker";

  commonServiceConfig = {
    User = cfg.user;
    Group = cfg.group;
    StateDirectory = "speedtracker";
    Environment = [
      "SPEEDTRACKER_DB=${stateDir}/speed.db"
      "HOME=${stateDir}"
      "PYTHONDONTWRITEBYTECODE=1"
    ];
    NoNewPrivileges = true;
    PrivateTmp = true;
    ProtectSystem = "strict";
    ProtectHome = true;
    ProtectKernelTunables = true;
    ProtectControlGroups = true;
  };
in
{
  options.services.speedtracker = {
    enable = lib.mkEnableOption "the internet speed tracker collector and web app";

    package = lib.mkOption {
      type = lib.types.package;
      default = defaultPackage;
      defaultText = lib.literalMD "a copy of this repository";
      description = ''
        Package containing `collector/`, `speedtracker/`, and `webapp/`.
        The default copies this repository into the Nix store, so changes to
        the source require `nixos-rebuild switch`.
      '';
    };

    user = lib.mkOption {
      type = lib.types.str;
      default = "speedtracker";
      description = "User that runs the collector and web app.";
    };

    group = lib.mkOption {
      type = lib.types.str;
      default = "speedtracker";
      description = "Group that runs the collector and web app.";
    };

    port = lib.mkOption {
      type = lib.types.port;
      default = 8765;
      description = "TCP port for the web app.";
    };

    interval = lib.mkOption {
      type = lib.types.str;
      default = "30min";
      example = "15min";
      description = ''
        Time between speed tests, as a systemd time span (OnUnitActiveSec).
      '';
    };

    speedtestPackage = lib.mkOption {
      type = lib.types.package;
      default = pkgs.librespeed-cli;
      defaultText = lib.literalExpression "pkgs.librespeed-cli";
      description = ''
        Package providing the speed test CLI. The default is LibreSpeed's FOSS
        client (`librespeed-cli`). Use `pkgs.ookla-speedtest` for the
        proprietary Ookla client, or any package that puts `librespeed-cli`,
        `speedtest`, or `speedtest-cli` on PATH.
      '';
    };

    speedtestProvider = lib.mkOption {
      type = lib.types.enum [ "auto" "librespeed" "ookla" "speedtest-cli" ];
      default = "librespeed";
      description = "Which speed test CLI to use. `auto` detects from PATH, preferring LibreSpeed.";
    };

    librespeedServers = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      default = [ ];
      example = [ "12345" ];
      description = ''
        Server IDs passed to `librespeed-cli --server`. Empty means let the
        client pick a server automatically.
      '';
    };

    pythonPackage = lib.mkOption {
      type = lib.types.package;
      default = pkgs.python3;
      description = "Python interpreter used to run the collector and web app.";
    };

    openFirewall = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Open the web app port in the NixOS firewall for LAN access.";
    };
  };

  config = lib.mkIf cfg.enable {
    users.groups = lib.mkIf (cfg.group == "speedtracker") {
      speedtracker = { };
    };

    users.users = lib.mkIf (cfg.user == "speedtracker") {
      speedtracker = {
        isSystemUser = true;
        group = cfg.group;
        home = stateDir;
        createHome = false;
        description = "Internet speed tracker service user";
      };
    };

    systemd.services.speedtracker-collector = {
      description = "Internet speed tracker measurement";
      wants = [ "network-online.target" ];
      after = [ "network-online.target" ];
      path = [ cfg.speedtestPackage cfg.pythonPackage ];
      serviceConfig = commonServiceConfig // {
        Type = "oneshot";
        Environment = commonServiceConfig.Environment ++ [
          "SPEEDTEST_PROVIDER=${cfg.speedtestProvider}"
        ] ++ lib.optional (cfg.librespeedServers != [ ]) (
          "LIBRESPEED_SERVER=${lib.concatStringsSep "," cfg.librespeedServers}"
        );
        ExecStart = "${cfg.pythonPackage}/bin/python3 ${cfg.package}/collector/run_test.py";
        TimeoutStartSec = "5min";
      };
    };

    systemd.timers.speedtracker-collector = {
      description = "Periodic internet speed tracker measurement";
      wantedBy = [ "timers.target" ];
      timerConfig = {
        OnBootSec = "2min";
        OnUnitActiveSec = cfg.interval;
        AccuracySec = "30s";
        RandomizedDelaySec = "30s";
      };
    };

    systemd.services.speedtracker-web = {
      description = "Internet speed tracker web app";
      wantedBy = [ "multi-user.target" ];
      after = [ "network.target" ];
      path = [ cfg.pythonPackage ];
      serviceConfig = commonServiceConfig // {
        Type = "simple";
        Environment = commonServiceConfig.Environment ++ [
          "SPEEDTRACKER_HOST=0.0.0.0"
          "SPEEDTRACKER_PORT=${toString cfg.port}"
        ];
        ExecStart = "${cfg.pythonPackage}/bin/python3 ${cfg.package}/webapp/app.py";
        Restart = "on-failure";
        RestartSec = 5;
      };
    };

    networking.firewall.allowedTCPPorts = lib.mkIf cfg.openFirewall [ cfg.port ];
  };
}
