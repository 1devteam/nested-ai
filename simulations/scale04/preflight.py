import sys
from .service import Services
s=Services(*sys.argv[1:])
try:s.start(); print("ACTUAL MIGRATION AND SERVICE READY")
finally:s.close()
