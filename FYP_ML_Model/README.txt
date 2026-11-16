FYP - Deadline-Risk Prediction Model (macOS)
=============================================
1. Put student_performance_dataset.csv inside the data/ folder.
2. XGBoost on Mac needs OpenMP. Install Homebrew (https://brew.sh) if you don't have it, then run:
     brew install libomp
3. Open Terminal in this folder and run:
     python3 -m venv venv
     source venv/bin/activate
     pip install -r requirements.txt
4. Open FYP_Deadline_Risk_Model.ipynb in VS Code (choose the "venv" kernel at the top right)
   or run:  jupyter notebook
   Then Run All. It takes about 5-10 minutes (GridSearch tuning).
Outputs:
  figures/  - every chart as PNG, ready for Chapter 4 and 5
  models/   - risk_model.joblib + risk_model_meta.json, loaded by the Streamlit app
