"""Tests must not add bytecode to hash-pinned grader/fixture trees."""
import sys
sys.dont_write_bytecode = True
