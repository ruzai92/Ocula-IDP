from setuptools import setup, find_packages

with open("requirements.txt") as f:
	install_requires = f.read().strip().split("\n")

# get version from __version__ variable in ocula_idp/__init__.py
from ocula_idp import __version__ as version

setup(
	name="ocula_idp",
	version=version,
	description="OCR receipt extractor PoC",
	author="Ahmad Ruzaini",
	license="MIT",
	author_email="ahmad.ruzaini@ums.edu.my",
	packages=find_packages(),
	zip_safe=False,
	include_package_data=True,
	install_requires=install_requires
)
