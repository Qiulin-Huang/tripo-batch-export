"""Entry point for the Windows portable build."""
from multiprocessing import freeze_support

if __name__ == "__main__":
    freeze_support()
    from tripo_batch.desktop import main
    main()
