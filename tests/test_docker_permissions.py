import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class DockerPermissionTests(unittest.TestCase):
    def test_compose_services_do_not_force_root(self):
        for relative_path in ("docker-compose.yml", "docker-compose.dev.yml"):
            with self.subTest(compose=relative_path):
                compose = (ROOT / relative_path).read_text(encoding="utf-8")
                self.assertNotIn('user: "0:0"', compose)
                self.assertIn("PUID=${PUID:-1000}", compose)
                self.assertIn("PGID=${PGID:-1000}", compose)

    def test_entrypoint_supports_puid_pgid_and_drops_privileges(self):
        entrypoint = (
            ROOT / "docker-entrypoint.sh"
        ).read_text(encoding="utf-8")

        self.assertIn('puid="${PUID:-1000}"', entrypoint)
        self.assertIn('pgid="${PGID:-1000}"', entrypoint)
        self.assertIn('exec gosu "$puid:$pgid" "$@"', entrypoint)
        self.assertIn('chown "$puid:$pgid" /app', entrypoint)
        self.assertIn(
            'printf "accounts: []\\n" > /app/config.yml',
            entrypoint,
        )

    def test_dockerfile_copies_and_normalizes_entrypoint(self):
        dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn(
            "COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh",
            dockerfile,
        )
        self.assertIn("sed -i 's/\\r$//' /usr/local/bin/docker-entrypoint.sh", dockerfile)


if __name__ == "__main__":
    unittest.main()
