{
  description = "Local internet speed tracker";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";

  outputs = { self, nixpkgs }:
    let
      systems = [ "x86_64-linux" ];
      forAllSystems = nixpkgs.lib.genAttrs systems;

      src = nixpkgs.lib.cleanSource ./.;

      mkPackage = pkgs: pkgs.runCommand "speedtracker" { } ''
        mkdir -p $out
        cp -r ${src}/speedtracker $out/
        cp -r ${src}/collector $out/
        cp -r ${src}/webapp $out/
      '';
    in
    {
      nixosModules.speedtracker = ./nixos/speedtracker.nix;
      nixosModules.default = self.nixosModules.speedtracker;

      packages = forAllSystems (system:
        let
          pkgs = nixpkgs.legacyPackages.${system};
        in
        {
          default = mkPackage pkgs;
        });

      checks = forAllSystems (system:
        let
          pkgs = nixpkgs.legacyPackages.${system};
        in
        {
          tests = pkgs.runCommand "speedtracker-tests" {
            nativeBuildInputs = [ pkgs.python3 ];
          } ''
            cp -r ${src}/tests ./tests
            cp -r ${src}/speedtracker ./speedtracker
            cp -r ${src}/collector ./collector
            python3 -m unittest discover -s tests -v
            touch $out
          '';
        });
    };
}
