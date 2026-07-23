import os
import json
import sys
import unittest
from unittest.mock import patch, MagicMock, mock_open

# Lisätään nykyinen hakemisto hakuympäristöön, jotta main.py voidaan ladata
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
from main import run_audit

class TestWorkspaceAuditor(unittest.TestCase):
    
    @patch.dict(os.environ, {"OAUTH_TOKEN_JSON": '{"token": "fake_token", "refresh_token": "fake_refresh", "client_id": "fake_id", "client_secret": "fake_secret"}'})
    @patch("main.build")
    @patch("main.Repo")
    @patch("builtins.open", new_callable=mock_open)
    @patch("os.makedirs")
    @patch("os.path.exists")
    @patch("shutil.rmtree")
    def test_run_audit_success(self, mock_rmtree, mock_exists, mock_makedirs, mock_file_open, mock_repo, mock_build):
        """Testaa, että auditointiajo suoritetaan onnistuneesti kun kaikki APIt vastaavat oikein."""
        
        # Määritetään mock-vastaukset Google API -palveluille
        mock_directory = MagicMock()
        mock_vault = MagicMock()
        mock_ac = MagicMock()
        mock_ci = MagicMock()
        
        # Asetetaan build-kutsujen palauttamat mock-palvelut
        mock_build.side_effect = lambda service, version, credentials=None: {
            "admin": mock_directory,
            "vault": mock_vault,
            "accesscontextmanager": mock_ac,
            "cloudidentity": mock_ci
        }[service]
        
        # Määritetään mock-vastaukset kunkin rajapinnan execute()-kutsulle
        mock_directory.customers().get().execute.return_value = {"customerDomain": "falko.fi"}
        mock_directory.domains().list().execute.return_value = {"domains": []}
        mock_directory.orgunits().list().execute.return_value = {"organizationUnits": []}
        mock_directory.users().list().execute.return_value = {"users": []}
        mock_directory.groups().list().execute.return_value = {"groups": []}
        mock_vault.matters().list().execute.return_value = {"matters": []}
        mock_ci.policies().list().execute.return_value = {"policies": []}
        
        # Access Context Manager -mockit
        mock_ac.accessPolicies().list().execute.return_value = {"accessPolicies": [{"name": "accessPolicies/123"}]}
        mock_ac.accessPolicies().accessLevels().list().execute.return_value = {"accessLevels": []}
        
        # Asetetaan tarvittavat ympäristömuuttujat
        with patch.dict(os.environ, {"GCP_ORGANIZATION_ID": "123456789", "GITHUB_TOKEN": "local", "GITHUB_REPO": "jaakkokorhonen/cep"}):
            # Asetetaan Git-mockit
            mock_exists.return_value = True
            mock_repo_instance = MagicMock()
            mock_repo.clone_from.return_value = mock_repo_instance
            mock_repo_instance.is_dirty.return_value = True
            
            # Suoritetaan ajo
            run_audit()
            
            # Varmistetaan, että git clone ja commit/push suoritettiin
            mock_repo.clone_from.assert_called_once()
            mock_repo_instance.git.add.assert_called_with("audit-log/")
            mock_repo_instance.index.commit.assert_called_once()
            mock_repo_instance.remotes.origin.push.assert_called_once()
            
            # Varmistetaan, että tiedostoja yritettiin kirjoittaa
            mock_file_open.assert_called()

    @patch.dict(os.environ, {})
    def test_run_audit_missing_config(self):
        """Testaa, että ajo pysähtyy koodilla 1, jos OAUTH_TOKEN_JSON puuttuu."""
        with self.assertRaises(SystemExit) as cm:
            run_audit()
        self.assertEqual(cm.exception.code, 1)

if __name__ == "__main__":
    unittest.main()
